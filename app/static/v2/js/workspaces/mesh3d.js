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
  const panels = qs("#mesh3d-image-panels");
  const drop = qs("#mesh3d-drop");
  const original = qs("#mesh3d-original");
  const conditioned = qs("#mesh3d-conditioned");
  const prepStatus = qs("#mesh3d-prep-status");
  const padding = qs("#mesh3d-padding");
  let imageFile = null, originalUrl = "", preparedId = "", preparing = false;
  let revision = 0;
  const specs = [
    ["ss_steps","SS Flow steps",25,10,100,1],
    ["ss_cfg_strength","SS CFG",5,0,10,0.5],
    ["ss_cfg_min","SS CFG interval min",0.5,0,1,0.05],
    ["ss_cfg_max","SS CFG interval max",1,0,1,0.05],
    ["ss_rescale_t","SS rescale t",3,0.1,10,0.1],
    ["vflow_steps","V-Flow steps",24,8,96,1],
    ["cfg_strength","V-Flow CFG",3,0,10,0.5],
    ["rescale_t","V-Flow rescale t",1,0.1,10,0.1],
    ["inference_threshold","Vertex threshold",0.5,0.1,0.9,0.05],
    ["tflow_steps","T-Flow steps",50,10,150,1],
    ["edge_threshold","Edge threshold",0,-0.5,0.5,0.05],
    ["max_ring_size","Max ring size",12,3,24,1]
  ];
  const optionHost = qs("#mesh3d-options");
  const optionInputs = new Map();
  for (const [key,label,value,min,max,step] of specs) {
    const field = document.createElement("label");
    field.className = "mesh3d-field";
    const caption = document.createElement("span");
    caption.textContent = label;
    const input = document.createElement("input");
    Object.assign(input,{type:"number",value:String(value),min:String(min),max:String(max),step:String(step)});
    input.required = true;
    input.addEventListener("input",()=>{qs("#mesh3d-preset").value="custom";});
    field.append(caption,input); optionHost.append(field); optionInputs.set(key,input);
  }
  for (const [key,label] of [["fill_open_rings","Закрывать небольшие отверстия"],["fix_normals","Исправлять ориентацию граней"]]) {
    const field = document.createElement("label"); field.className="mesh3d-field";
    const caption = document.createElement("span"); caption.textContent=label;
    const input=document.createElement("input"); input.type="checkbox"; input.checked=true;
    input.addEventListener("change",()=>{qs("#mesh3d-preset").value="custom";});
    field.append(caption,input); optionHost.append(field); optionInputs.set(key,input);
  }
  const options = () => Object.fromEntries([...optionInputs].map(([key,input])=>[key,input.type==="checkbox"?input.checked:Number(input.value)]).concat([["crop_padding",Number(padding.value)]]));
  qs("#mesh3d-preset").addEventListener("change",event=>{
    const preset=event.target.value;
    if(preset==="custom") return;
    for(const [key,,value] of specs) optionInputs.get(key).value=String(value);
    const steps=preset==="fast"?[15,16,30]:preset==="quality"?[50,48,100]:[25,24,50];
    ["ss_steps","vflow_steps","tflow_steps"].forEach((key,i)=>optionInputs.get(key).value=String(steps[i]));
    optionInputs.get("fill_open_rings").checked=true;
    optionInputs.get("fix_normals").checked=true;
  });
  qs("#mesh3d-random").addEventListener("click",()=>{qs("#mesh3d-seed").value=String(crypto.getRandomValues(new Uint32Array(1))[0] & 0x7fffffff);});

  const forgetPrepared = async id => {
    if (!id) return;
    try { await fetchJson("/api/jobs/"+encodeURIComponent(id),{method:"DELETE"}); } catch (_) {}
  };
  async function prepare() {
    if (!imageFile || mode!=="image" || preparing || submitting) return;
    if (!padding.reportValidity()) {conditioned.hidden=true;setSubmitState();return;}
    const token=++revision;
    const previous=preparedId;
    preparedId=""; conditioned.hidden=true; conditioned.removeAttribute("src");
    preparing=true; prepStatus.textContent="Резервируем RTX 3090 для подготовки…"; setSubmitState();
    try {
      await forgetPrepared(previous);
      const data=new FormData();
      data.set("source",imageFile); data.set("mode","prepare"); data.set("title","Подготовка изображения");
      data.set("gpu_target","rtx3090"); data.set("options",JSON.stringify({crop_padding:Number(padding.value)}));
      const result=await fetchJson("/api/mesh3d/generate",{method:"POST",body:data});
      const id=result.job_id;
      for(let i=0;i<180;i++){
        await new Promise(resolve=>setTimeout(resolve,2000));
        const state=await fetchJson("/api/mesh3d/state");
        const job=(state.jobs||[]).find(j=>j.id===id);
        if (!job) throw Error("Задача подготовки удалена.");
        if(job.status==="done"){
          if(token!==revision || mode!=="image"){await forgetPrepared(id);return;}
          conditioned.src="/api/mesh3d/prepared/"+encodeURIComponent(id);
          await conditioned.decode();
          if(token!==revision || mode!=="image"){await forgetPrepared(id);return;}
          preparedId=id; conditioned.hidden=false;
          prepStatus.textContent="Готово · этот PNG уйдёт в нейросеть";
          return;
        }
        if(job.status==="failed"||job.status==="canceled") throw Error(job.error||"Подготовка не завершена.");
        if(token===revision) prepStatus.textContent=job.stage||"Подготовка изображения…";
      }
      throw Error("Подготовка пока не завершилась. Проверьте очередь.");
    } catch(error) {
      if(token===revision) prepStatus.textContent=error.message+" · нажмите «Подготовить заново».";
    } finally {
      preparing=false; setSubmitState(); await updateSlots(); refreshData();
      if(token!==revision && mode==="image" && imageFile) prepare();
    }
  }
  function selectImage(next){
    if(!next || submitting) return;
    if(!/\.(png|jpe?g|webp)$/i.test(next.name)){showToast("Нужен PNG, JPG или WebP","error");return;}
    revision++;
    if(originalUrl) URL.revokeObjectURL(originalUrl);
    imageFile=next; originalUrl=URL.createObjectURL(next);
    original.src=originalUrl; original.hidden=false;
    qs("#mesh3d-drop-label").textContent=next.name;
    conditioned.hidden=true;
    if(preparing) prepStatus.textContent="Завершаем предыдущую подготовку…";
    else prepare();
    setSubmitState();
  }
  drop.addEventListener("click",()=>file.click());
  drop.addEventListener("dragover",event=>{event.preventDefault();drop.classList.add("dragging");});
  drop.addEventListener("dragleave",()=>drop.classList.remove("dragging"));
  drop.addEventListener("drop",event=>{event.preventDefault();drop.classList.remove("dragging");selectImage(event.dataTransfer.files[0]);});
  qs("#mesh3d-prepare").addEventListener("click",prepare);
  padding.addEventListener("change",()=>{
    if(!imageFile)return;
    revision++; conditioned.hidden=true;
    if(preparing) prepStatus.textContent="Переподготовка после текущей задачи…";
    else prepare();
    setSubmitState();
  });

  count.addEventListener("input", () => { countLabel.textContent = count.value; });

  const setSubmitState = () => {
    submit.disabled = submitting || !selected || (mode === "image"
      ? !imageReady || !preparedId || conditioned.hidden || preparing || !padding.checkValidity() : !file.files?.length);
    drop.disabled=submitting; padding.disabled=submitting||mode==="mesh";
    qs("#mesh3d-prepare").disabled=preparing||submitting||!imageFile;
  };
  file.addEventListener("change", () => {if(mode==="image") selectImage(file.files[0]);setSubmitState();});

  const renderSlots = () => {
    for (const button of buttons) {
      const target = button.dataset.mesh3dGpu;
      const slot = slots.get(target);
      const supported = mode === "mesh" || (target === "rtx3090" && imageReady);
      const available = !!slot?.available && supported;
      button.disabled = !available || submitting;
      button.classList.toggle("available", available);
      if (!available && selected === target) selected = "";
      if (available && mode==="image") selected=target;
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
    panels.hidden=mode!=="image";
    qs("#mesh3d-advanced").hidden=mode!=="image";
    qs("#mesh3d-file-field").hidden=mode==="image";
    file.required=mode==="mesh";
    padding.disabled=mode==="mesh";
    for(const input of optionInputs.values()) input.disabled=mode==="mesh";
    if(mode==="image" && imageFile && (!preparedId||conditioned.hidden) && !preparing) prepare();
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
        '<small>' + (job.payload?.mode === "prepare" ? "Подготовка изображения" : job.payload?.mode === "image" ? "Image → LowPoly" : "GLB → LowPoly") + ' · ' + escapeHtml(displayState(job)) + ' · ' + escapeHtml(job.gpu_target || "") +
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
      ' · ' + escapeHtml(fmtDate(item.created_at)) + '</small>' +
      (Number.isInteger(item.stats?.triangles) ? '<small>Факт: ' + escapeHtml(String(item.stats.vertices)) +
      ' вершин · ' + escapeHtml(String(item.stats.triangles)) + ' треуг. · открытые рёбра: ' +
      escapeHtml(String(item.stats.open_edges)) + ' · неманифолдные: ' + escapeHtml(String(item.stats.nonmanifold_edges)) +
      ' · winding: ' + (item.stats.winding_consistent ? 'OK' : 'ошибки') + '</small>' : '') + '</div>' +
      '<div class="mesh3d-item-actions"><button data-mesh3d-action="preview">Показать</button><a href="' + escapeHtml(item.url) + '?download=true">Скачать GLB</a>' +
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
    if (submit.disabled) return;
    const target = selected;
    const data = new FormData(form);
    data.set("gpu_target", target);
    data.set("mode", mode);
    if(mode==="image"){
      data.delete("source"); data.set("prepared_id",preparedId);
      data.set("options",JSON.stringify(options()));
    }
    submitting = true;
    status.textContent = "Загружаем исходник и резервируем GPU…";
    setSubmitState();
    try {
      const result = await fetchJson("/api/mesh3d/generate", { method: "POST", body: data });
      status.textContent = "Задание " + String(result.job_id || "").slice(0, 8) + " добавлено в очередь.";
      showToast("3D-генерация запущена на " + target.toUpperCase());
      if(mode==="mesh") file.value = "";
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

  const dialog=qs("#mesh3d-preview");
  const viewerHost=qs("#mesh3d-viewer-host");
  const viewerStatus=qs("#mesh3d-viewer-status");
  let viewerModule=null, previewRevision=0;
  qs("#mesh3d-preview-close").addEventListener("click",()=>dialog.close());
  dialog.addEventListener("close",()=>{previewRevision++;viewerHost.replaceChildren();});
  async function showPreview(assetId,title){
    const token=++previewRevision;
    qs("#mesh3d-preview-title").textContent=title||"3D-превью";
    viewerHost.replaceChildren();
    viewerStatus.textContent="Загрузка 3D-превью…";
    if(!dialog.open)dialog.showModal();
    try{
      viewerModule ||= import("/static/vendor/model-viewer-4.1.0.min.js");
      await viewerModule;
      if(token!==previewRevision||!dialog.open)return;
      const viewer=document.createElement("model-viewer");
      viewer.setAttribute("camera-controls","");
      viewer.setAttribute("alt",title||"3D-модель");
      viewer.setAttribute("shadow-intensity","0.5");
      viewer.addEventListener("load",()=>{viewerStatus.textContent="Перетаскивание: вращение · колесо: масштаб";});
      viewer.addEventListener("error",()=>{viewerStatus.textContent="Не удалось загрузить GLB. Попробуйте скачать файл.";});
      viewer.setAttribute("src","/api/mesh3d/assets/"+encodeURIComponent(assetId)+"/file");
      viewerHost.append(viewer);
    }catch(error){viewerModule=null;viewerStatus.textContent="Не установлен локальный model-viewer. Проверьте инструкцию установки.";}
  }
  root.addEventListener("click", async (event) => {
    const action = event.target.closest("[data-mesh3d-action]");
    if (!action) return;
    const command = action.dataset.mesh3dAction;
    const jobId = action.closest("[data-mesh3d-job]")?.dataset.mesh3dJob;
    const assetId = action.closest("[data-mesh3d-asset]")?.dataset.mesh3dAsset;
    if(command==="preview" && assetId){showPreview(assetId,action.closest("[data-mesh3d-asset]").querySelector("strong")?.textContent);return;}
    if(command==="dismiss" && jobId===preparedId){preparedId="";conditioned.hidden=true;prepStatus.textContent="Подготовьте изображение заново.";setSubmitState();}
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
  for(const input of optionInputs.values()) input.disabled=true;
  setSubmitState();
})();
