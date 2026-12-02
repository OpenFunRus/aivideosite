# Локальная 3D-лаборатория LATO.2

**Статус:** Mesh-to-Mesh был проверен пользователем на сервере (получен GLB). Image-to-Mesh добавлен в код, но его GPU-инференс ещё не проверен. Новая вкладка **3D-модели** в AI Video Site — самостоятельная фабрика ассетов для проектов, включая MyGoodColony. Игровые исходники остаются в **другом** репозитории; сюда не переносим код самой игры.

## Что действительно готово в коде

- Режим **GLB → LowPoly**: загрузка бинарного glTF 2.0 до 100 МиБ, диапазон 200–5000 вершин, seed 0…2147483647.
- RTX3090 или RTX2080 выбираются вручную; используются **существующие атомарные бронирования** site/LLM manager. H3/Gemma и LATO.2 не должны одновременно резервировать одну GPU через сайт.
- Задачи в SQLite `kind=mesh3d_lato2`, общая очередь, отдельная библиотека `mesh3d_assets`, изоляция результатов по владельцу, скачивание GLB.
- ComfyUI API workflow с конкретным официальным типом узла `LATO2Remesh`, включёнными `remove_inner_walls` и `rebuild_surface`.
- Временно загруженные исходники хранятся в `data/uploads/`, копии для ComfyUI — в `/opt/ai/ComfyUI/input/aivideosite3d/<job_id>/`, финальные GLB — `data/mesh3d/assets/`. Ошибки сохраняют источник для Retry; успешные/отменённые задачи освобождают входной файл.
- Файлы GLB не попадают в видеобиблиотеку MP4 и FFmpeg-монтаж.

**Не готово / не входит в текущий объём:** Multi-View, text-to-3D, автоматическое запекание текстур, риггинг, анимации, интерактивный Three.js-просмотр GLB внутри сайта. Результат обоих режимов — геометрия без UV, исходных текстур и скелета.

## Почему можно использовать текущую машину

Актуальная архитектура `aivideosite`:
- FastAPI: `/opt/ai/aivideosite`, один Uvicorn worker, порт 8000;
- одна установленная кодовая база ComfyUI: `/opt/ai/ComfyUI`;
- `comfyui.service`: `CUDA_VISIBLE_DEVICES=0`, RTX3090, порт 8188;
- `comfyui-secondary.service`: `CUDA_VISIBLE_DEVICES=1`, RTX2080 mod 22 GB, порт 8189;
- SQLite + app/worker.py и LLM manager для бронирования GPU;
- оба ComfyUI используют **один** `custom_nodes`, `input` и `output` на файловой системе.

Из-за общего каталога `custom_nodes` расширение LATO.2 ставится **один раз**, после чего перезапускаются **оба** экземпляра. У LATO.2 свой Python runtime — он не заменяет Python окружение H3.

## Этап 1 — первоначальная установка ремешинга на Ubuntu

Если GLB → LowPoly уже работает, этот раздел повторно выполнять не надо. Для нового режима сразу перейдите к этапу 2 ниже.

**До начала:** не должно быть активных видеогенераций/Gemma-ответов. Скопируй важный `.env` и базу SQLite; не делай резервные копии с паролями в GitHub. Все команды на самой Linux-машине, под пользователем, у которого есть права на `/opt/ai`.

### 1. Проверить машину и выполнить backup

```bash
nvidia-smi --query-gpu=index,name,memory.total,memory.free --format=csv
df -h /opt/ai
python3 --version
systemctl status comfyui.service comfyui-secondary.service aivideosite.service --no-pager
cd /opt/ai/aivideosite
git status --short
```

**Требования расширения:** Python 3.10+ для установщика, NVIDIA CUDA, минимум 8 ГБ VRAM и около 13 ГБ диска. RTX2080 модифицирована; сначала проверь работу на RTX3090, затем на второй.

Перед обновлением убедись, что незакоммиченных локальных изменений нет. Для сохранения базы/настроек при необходимости останови сайт и сделай backup в **закрытую** папку вне GitHub.

### 2. Установить LATO.2 в общий ComfyUI

```bash
cd /opt/ai/ComfyUI/custom_nodes
git clone https://github.com/sakalond/ComfyUI-LATO2.git
cd ComfyUI-LATO2
python3 install_lato2.py
```

Официальный установщик клонирует LATO.2 в свой `vendor/`, создаёт отдельную среду Python 3.12 / PyTorch CUDA 12.8 и скачивает веса в `/opt/ai/ComfyUI/models/lato2`. Он **не должен устанавливать пакеты в** `/opt/ai/ComfyUI/.venv`. Если загрузка или установка оборвалась, прочитай вывод терминала — не устанавливай зависимости вслепую в H3 venv.

Документация расширения: https://github.com/sakalond/ComfyUI-LATO2

### 3. Перезапустить оба ComfyUI после завершения задач

```bash
sudo systemctl restart comfyui.service comfyui-secondary.service
systemctl status comfyui.service comfyui-secondary.service --no-pager
journalctl -u comfyui.service -n 100 --no-pager
journalctl -u comfyui-secondary.service -n 100 --no-pager
```

Проверить, что узел появился на обоих портах (вывод должен содержать `LATO2Remesh`):

```bash
curl -fsS http://127.0.0.1:8188/object_info/LATO2Remesh | python3 -m json.tool | head -40
curl -fsS http://127.0.0.1:8189/object_info/LATO2Remesh | python3 -m json.tool | head -40
```

Если одна из GPU не работает с LATO.2, в браузере выбирай только другую до устранения причины. Сам ComfyUI может успешно загрузить узел, но настоящий GPU inference всё равно нужно проверить.

### 4. Обновить AI Video Site

```bash
cd /opt/ai/aivideosite
git pull --ff-only origin main
sudo systemctl restart aivideosite.service
systemctl status aivideosite.service --no-pager
journalctl -u aivideosite.service -n 80 --no-pager
```

Никаких дополнительных Python dependencies для FastAPI-сайта нет: используются уже установленные `requests` и стандартная библиотека. Не нужно трогать `.env`, конфиг MiniMax H3 или моделям Gemma.

**Установка не запускает 3D-генерацию сама:** модель будет скачана установщиком, но реальные кадры/меши создаются только после команды через сайт.

### 5. Локальные проверки сайта после git pull

Запускать из Python-окружения самого сайта. Это **не GPU-тест**, а проверка маршрутов, SQLite, валидации GLB и построения ComfyUI workflow:

```bash
cd /opt/ai/aivideosite
source .venv/bin/activate
python -m unittest discover -s tests -p 'test_mesh3d.py' -v
python -m compileall -q app
```

Эти команды не устанавливают пакеты и не меняют H3 / ComfyUI. Если проверка покажет ошибку, не приступай к GPU-генерации: сохрани её текст для исправления.

### 6. Первый тест из браузера

1. Открыть `http://IP_ВМ:8000/`, войти под своим профилем.
2. Найти новую вкладку **3D-модели**.
3. Загрузить исходный GLB мужчины TRELLIS.2, назвать его `Male_TPose`.
4. Задать **1600 вершин**, `seed=42`.
5. Выбрать **свободную RTX3090** и нажать генерацию.
6. Наблюдать статус в «Мои 3D-задачи». Готовый GLB должен появиться ниже в библиотеке.
7. Скачать GLB и открыть в Blender: проверить количество вершин, T-позу, силуэт, отсутствие крупных дыр; материалы и скелет не ожидаются.
8. Повторить `seed=123` или `3000` вершин; сравнить геометрию.
9. Только после успешной RTX3090 — отдельно проверить RTX2080 (если node и runtime работают).
10. Проверить, что старая генерация H3, Gemma и библиотека видео работают после обновления и выбор занятой карты не разрешён.

После теста прислать скриншоты вкладки, имя модели и строки из `journalctl -u comfyui` / `journalctl -u aivideosite` при ошибке.

## Согласованный объём

Два режима LATO.2: Mesh-to-Mesh и Image-to-Mesh. Pixal3D, text-to-3D, генераторы изображений и многовидовая реконструкция не устанавливаются.

## Ограничения и безопасность

- Нельзя параллельно запускать LATO через ComfyUI GUI в обход сайта на той же карте: GPU reservation об этом не узнает.
- При активной LATO-задаче общий ComfyUI H3 сможет держать память загруженных моделей; если OOM, сначала вручную освободить кеш/перезапустить нужную ComfyUI после остановки заданий.
- Результат LATO.2 создаёт **геометрию без текстур, UV и риггинга**; иногда тонкие детали сгибаются или узкие щели закрываются.
- Пользовательский сайт не имеет GPU-runtime, поэтому все проверки генерации нужны на Linux.
- Нельзя публиковать реальные пароли/ключи и файлы из `data/`.
- **Отмена уже работающего LATO-задания через сайт на первом этапе заблокирована** (HTTP 409), поскольку сторонний узел запускает самостоятельный Python-процесс. Отменить можно только задачу, ещё ожидающую исполнения. Не перезапускай ComfyUI и не выполняй ручные GPU-задачи на выбранной карте во время генерации.

## Проверенные сторонние источники

- https://github.com/sakalond/ComfyUI-LATO2 — установка, параметры, ограничения и лицензионные примечания.
- https://github.com/LoHhhha/LATO.2 — исходный генератор LowPoly-геометрии.

**Команды выше — инструкции для ручного выполнения.** На сервере они не запускались.


## Этап 2 — оригинальная LATO.2: Image → LowPoly

Два режима сайта: GLB → LowPoly (прежний ComfyUI-LATO2, обе карты) и Image → LowPoly (официальная LATO.2, первоначально RTX3090). Никаких генераторов изображений, Pixal3D или text-to-3D. В новом режиме TRELLIS используется только как встроенная sparse-structure стадия, BiRefNet — удаление фона. Модель выдаёт OBJ, сайт преобразует его в GLB в том же изолированном окружении. UV, текстуры, скелет не генерируются; исходная топология может иметь отверстия.

### Установка нового окружения (без полной сборки CUDA)

Не обновляйте vendor/LATO.2 рабочего ComfyUI-LATO2. Используется отдельный оригинальный репозиторий, проверенный по исходникам коммит 650b48fb1257c83ec1358f0c9f1d95d5cb9c7468. Полный upstream setup.sh --all оказался избыточным для Image-to-Mesh, а при одновременно активированных conda и .venv сайта pip попал в Python 3.12 сайта и сборка CuMesh завершилась ошибкой. Не повторяйте её. Из исходников Image-to-Mesh не следует необходимость CuMesh для построения сетки из изображения; проверяем минимальный стек на готовых колёсах. GPU-runtime пока не проверен.

Если репозиторий и conda-окружение уже созданы, не нужно создавать их заново. Для новой установки в отдельном терминале под openfun (не root):

```bash
cd /opt/ai
git clone https://github.com/LoHhhha/LATO.2.git LATO.2-image
cd LATO.2-image
git checkout 650b48fb1257c83ec1358f0c9f1d95d5cb9c7468
conda create -p /opt/ai/lato2-image-envs/lato2-image python=3.10 pip -y
```

Во всех командах используем абсолютный путь интерпретатора, не голый pip и не setup.sh. Если Python отсутствует, сперва исправить создание conda env. Если версия/путь неверны, не продолжать.

```bash
cd /opt/ai/LATO.2-image
PY=/opt/ai/lato2-image-envs/lato2-image/bin/python
"$PY" -I -c 'import sys; print(sys.executable); print(sys.version); assert sys.version_info[:2] == (3,10)'
"$PY" -I -m pip --version
```

Устанавливать по блокам; если одна команда завершилась ошибкой, не переходить к следующей:

```bash
"$PY" -I -m pip install torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cu124
"$PY" -I -m pip install --only-binary=:all: --no-deps xformers==0.0.29.post2 --index-url https://download.pytorch.org/whl/cu124
"$PY" -I -m pip install --only-binary=:all: spconv-cu124==2.3.8
"$PY" -I -m pip install --no-index --only-binary=:all: torch-scatter -f https://data.pyg.org/whl/torch-2.6.0+cu124.html
"$PY" -I -m pip install 'numpy<2' 'opencv-python-headless<4.12' scipy scikit-image kornia timm einops tqdm prettytable accelerate 'transformers>=4.44,<5' huggingface_hub safetensors trimesh pillow psutil easydict plyfile zstandard
"$PY" -I -m pip check
```

Проверить imports и поддержку CUDA (при свободной RTX3090):

```bash
CUDA_VISIBLE_DEVICES=0 "$PY" -I -c 'import torch, torchvision, spconv.pytorch, torch_scatter, xformers.ops, transformers, timm, trimesh; print(torch.__version__, torch.version.cuda, torch.cuda.get_device_name(0)); assert torch.cuda.is_available()'
SPARSE_ATTN_BACKEND=xformers "$PY" scripts/image_e2e_inference.py --help
"$PY" scripts/ckpt_download.py
```

xFormers 0.0.29.post2 соответствует PyTorch 2.6.0/CUDA 12.4 (официальный индекс PyTorch). Сайт устанавливает SPARSE_ATTN_BACKEND=xformers в дочернем процессе. Если ошибка импорта или отсутствующая зависимость — прислать точную ошибку, не устанавливать полный CUDA стек вслепую. Проверка --help не гарантирует, что весь путь инференса работает; дополнительные runtime-зависимости могут проявиться на GPU. Путь Python сайта задаётся LATO_IMAGE_PYTHON в .env только если отличается от стандартного пути; LATO_IMAGE_REPO по умолчанию /opt/ai/LATO.2-image.

После предыдущей неудачной установки проверить старое окружение, не удаляя пакеты и не переустанавливая torch:

```bash
/opt/ai/aivideosite/.venv/bin/python -m pip check
/opt/ai/aivideosite/.venv/bin/python -c 'import fastapi, PIL, requests; print("site imports OK")'
```

Если есть ошибки — сначала выяснить, какие пакеты реально были изменены. Не менять существующее окружение ComfyUI или сайт вслепую.

Первый запуск скачивает недостающие веса TRELLIS-image-large (только sparse-structure flow/decoder), BiRefNet и DINOv2 в ckpt. Сайт проверяет наличие Python, скрипта и шести LATO-чекпойнтов, но это не заменяет GPU-тест. BiRefNet использует доверенный код из своего модельного репозитория (trust_remote_code); перед коммерческой эксплуатацией проверьте версии и лицензии. Не запускайте вручную inference при работающих GPU-заданиях.

### Обновление сайта

После остановки всех генераций и резервного копирования .env/SQLite:

```bash
cd /opt/ai/aivideosite
git status --short
git pull --ff-only origin main
.venv/bin/python -m compileall -q app
.venv/bin/python -m unittest discover -s tests -p 'test_mesh3d.py' -v
sudo systemctl restart aivideosite.service
```

Перезапуск ComfyUI для Image-to-Mesh не требуется. Новый режим выполняется отдельным дочерним процессом в существующем GPU worker после освобождения VRAM ComfyUI, с той же бронью GPU. При запуске и до завершения процесса карта занята. Отмена работающих задач пока заблокирована, как в первом этапе. RTX2080 пока не включена для Image-to-Mesh из-за BF16 и CUDA-зависимостей; ремешинг сохраняет поддержку обеих GPU. При обновлении страницы Ctrl+F5 доступны два режима. Загрузить PNG/JPEG/WebP с одним объектом, 1600 вершин, seed 42, RTX3090; скачать GLB. Проверить затем ремешинг старого GLB и видеогенерацию. Запись числа вершин в библиотеке — целевое, а не измеренное число. Восстановление поверхности в новом режиме пока штатное upstream fill_open_rings, а не сторонний rebuild_surface узла ремешинга.

Логи: journalctl -u aivideosite.service -n 100 --no-pager. При ошибке прислать вывод. GPU-инференс, фактическое потребление VRAM и UI на сервере не проверялись.

## Image-to-Mesh: подготовка перед генерацией

Вкладка Image-to-Mesh принимает изображение по клику или drag & drop. Подготовка
BiRefNet запускается отдельной задачей той же GPU-очереди RTX3090; если карта
занята, повторите подготовку после освобождения. После завершения показывается
фактический RGB PNG 518×518. Изменение crop padding запускает подготовку заново.
Генерация копирует этот PNG в собственный файл задачи и через
`app/lato_image_entry.py` передаёт его в оригинальный pinned upstream inference,
минуя повторное удаление фона и crop. Старый API с исходным изображением остаётся
совместимым. Подготовленный PNG привязан к задаче и владельцу; удаление задачи
подготовки удаляет PNG. Для следующего seed не требуется повторять подготовку.
По-прежнему действуют ограничения 200–5000 целевых вершин и RTX3090 для Image-to-Mesh.
Профили Fast/Quality экспериментальные; изменение числа шагов не гарантирует
качество. Исправление ориентации граней опционально, без агрессивного ремешинга.

### Установка локального 3D-просмотра

На сервере из корня сайта:
```bash
mkdir -p app/static/vendor
curl -fL --retry 3 https://unpkg.com/@google/model-viewer@4.1.0/dist/model-viewer.min.js -o app/static/vendor/model-viewer-4.1.0.min.js.tmp
mv app/static/vendor/model-viewer-4.1.0.min.js.tmp app/static/vendor/model-viewer-4.1.0.min.js
curl -fL https://unpkg.com/@google/model-viewer@4.1.0/LICENSE -o app/static/vendor/model-viewer-LICENSE.txt
```
Viewer (Apache-2.0) загружается локально при открытии модалки, GLB выдаётся
авторизованным API. Обычные GLB LATO.2 не требуют внешних декодеров.
Без JS-бандла генерация и скачивание работают, но превью выдаст сообщение.
Не обновляйте оригинальную LATO.2 или Python-окружение ради этого этапа.

Проверки на сервере: `.venv/bin/python -m unittest discover -s tests -p test_mesh3d.py`;
проверить prepare, смену crop, два seed без повторной подготовки, модалку GLB,
удаление, занятый GPU и старый режим GLB → LowPoly. GPU/browser runtime не
проверены в среде разработки.

Новые Image-to-Mesh GLB сопровождаются JSON статистикой (фактические вершины,
треугольники, открытые и неманифолдные рёбра, winding, watertight).
Старые GLB без sidecar остаются доступны. После генерации дополнительно
проверяется пиксельное равенство исходного подготовленного PNG и upstream
source_cond.png. Это диагностические метрики, не гарантия корректного рига.
Симметризация, полный ремонт поверхности и кэш промежуточного объёма пока
не входят в этот этап.
