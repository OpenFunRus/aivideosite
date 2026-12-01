# Локальная 3D-лаборатория LATO.2 (первый этап)

**Статус:** Mesh-to-Mesh был проверен пользователем на сервере (получен GLB). Image-to-Mesh добавлен в код, но его GPU-инференс ещё не проверен. Новая вкладка **3D-модели** в AI Video Site — самостоятельная фабрика ассетов для проектов, включая MyGoodColony. Игровые исходники остаются в **другом** репозитории; сюда не переносим код самой игры.

## Что действительно готово в коде

- Режим **GLB → LowPoly**: загрузка бинарного glTF 2.0 до 100 МиБ, диапазон 200–5000 вершин, seed 0…2147483647.
- RTX3090 или RTX2080 выбираются вручную; используются **существующие атомарные бронирования** site/LLM manager. H3/Gemma и LATO.2 не должны одновременно резервировать одну GPU через сайт.
- Задачи в SQLite `kind=mesh3d_lato2`, общая очередь, отдельная библиотека `mesh3d_assets`, изоляция результатов по владельцу, скачивание GLB.
- ComfyUI API workflow с конкретным официальным типом узла `LATO2Remesh`, включёнными `remove_inner_walls` и `rebuild_surface`.
- Временно загруженные исходники хранятся в `data/uploads/`, копии для ComfyUI — в `/opt/ai/ComfyUI/input/aivideosite3d/<job_id>/`, финальные GLB — `data/mesh3d/assets/`. Ошибки сохраняют источник для Retry; успешные/отменённые задачи освобождают входной файл.
- Файлы GLB не попадают в видеобиблиотеку MP4 и FFmpeg-монтаж.

**Не готово / не входит в текущий объём:** Multi-View, text-to-3D, автоматическое запекание текстур, риггинг, анимации, интерактивный Three.js-просмотр GLB внутри сайта. В первой версии LATO **только перестраивает существующий mesh**; его GLB не содержит UV, исходных текстур и скелета. Текущий AI Video Site не нужно выдавать за Pixal3D/ComfyUI Asset Factory с этими возможностями.

## Почему можно использовать текущую машину

Актуальная архитектура `aivideosite`:
- FastAPI: `/opt/ai/aivideosite`, один Uvicorn worker, порт 8000;
- одна установленная кодовая база ComfyUI: `/opt/ai/ComfyUI`;
- `comfyui.service`: `CUDA_VISIBLE_DEVICES=0`, RTX3090, порт 8188;
- `comfyui-secondary.service`: `CUDA_VISIBLE_DEVICES=1`, RTX2080 mod 22 GB, порт 8189;
- SQLite + app/worker.py и LLM manager для бронирования GPU;
- оба ComfyUI используют **один** `custom_nodes`, `input` и `output` на файловой системе.

Из-за общего каталога `custom_nodes` расширение LATO.2 ставится **один раз**, после чего перезапускаются **оба** экземпляра. У LATO.2 свой Python runtime — он не заменяет Python окружение H3.

## Пошаговая установка на Ubuntu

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

## Прежние планы (отменены)

Pixal3D и генерация по тексту не входят в согласованный объём. Следующий раздел описывает прежний план, оставленный для истории.

Прежний план: **Pixal3D Multi-View (4 согласованных ракурса) → GLB высокого качества → LATO.2 → запекание материалов**. Pixal3D устанавливаем отдельно, после изучения актуальных весов/лицензий и потребления 24 ГБ RTX3090. Не подключаем его к H3 venv автоматически и не обещаем Multi-View силами LATO.2.

Далее: локальный генератор референсов по тексту, параметрические дома и предметы, предпросмотр GLB и пакетные задания. Анимации/риггинг персонажей — отдельный этап. Для коммерческих ассетов сохранять происхождение исходников, версии весов и лицензии.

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
- https://github.com/TencentARC/Pixal3D — кандидат для следующего этапа Multi-View.

**Команды выше — инструкции для ручного выполнения.** На сервере они не запускались.


## Этап 2 — оригинальная LATO.2: Image → LowPoly

Два режима сайта: GLB → LowPoly (прежний ComfyUI-LATO2, обе карты) и Image → LowPoly (официальная LATO.2, первоначально RTX3090). Никаких генераторов изображений, Pixal3D или text-to-3D. В новом режиме TRELLIS используется только как встроенная sparse-structure стадия, BiRefNet — удаление фона. Модель выдаёт OBJ, сайт преобразует его в GLB в том же изолированном окружении. UV, текстуры, скелет не генерируются; исходная топология может иметь отверстия.

### Установка нового окружения

Не обновляйте vendor/LATO.2 рабочего ComfyUI-LATO2! Его установщик привязан к более раннему коммиту. Требуется отдельный оригинальный репозиторий. Проверенный по исходникам коммит: 650b48fb1257c83ec1358f0c9f1d95d5cb9c7468. Требуются conda (например Miniforge), CUDA toolkit с nvcc и C/C++ toolchain для официального setup.sh. Официальное окружение Python 3.10 / torch 2.6.0 CUDA 12.4. Проверьте драйвер, nvcc и свободное место заранее; сборка CUDA-зависимостей может быть длительной. Установка производится под openfun, не root.

```bash
nvidia-smi
nvcc --version
conda --version
df -h /opt/ai
cd /opt/ai
git clone https://github.com/LoHhhha/LATO.2.git LATO.2-image
cd LATO.2-image
git checkout 650b48fb1257c83ec1358f0c9f1d95d5cb9c7468
export CONDA_ENVS_PATH=/opt/ai/lato2-image-envs
export LATO_ENV=lato2-image
. ./setup.sh --all
conda activate lato2-image
python -m pip install 'transformers>=4.44,<5' timm einops safetensors
python scripts/ckpt_download.py
```

Это официальный полный setup LATO.2 (включает сборку зависимостей, но не скачивание весов TRELLIS.2). Не выполнять в окружении H3 или ComfyUI! Дополнительные зависимости BiRefNet устанавливаются в новом окружении. Если CUDA toolkit не установлен или версия не соответствует сборке PyTorch, сперва установите подходящий CUDA toolkit 12.4 отдельно; не заменяйте действующий драйвер/системную CUDA вслепую. Проверяйте сообщения каждого шага: upstream setup.sh не гарантирует остановку при каждой ошибке pip.

```bash
which python
python -c 'import torch, spconv.pytorch, transformers, timm, safetensors, trimesh; print(torch.__version__, torch.cuda.is_available())'
python scripts/image_e2e_inference.py --help
```

Ожидаемый путь Python: /opt/ai/lato2-image-envs/lato2-image/bin/python. Если conda установила его в другом месте, внесите в .env сайта LATO_IMAGE_PYTHON=/фактический/путь/bin/python и LATO_IMAGE_REPO=/opt/ai/LATO.2-image (по умолчанию этот каталог уже используется). Существующие переменные .env не удалять. Не добавлять API-ключи в GitHub.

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
