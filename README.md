# AI Video Site

Локальная веб-панель для генерации и монтажа AI-видео через ComfyUI и FFmpeg.

## Что уже реализовано

Основной интерфейс доступен на корне сайта:

```text
http://IP_ВМ:8000/
```

Маршруты `/v2` и `/v2/` оставлены только как совместимые alias. Legacy V1 frontend удалён.

### Видео

- единая форма генерации MiniMax H3;
- качество: 480p / 720p / 1080p;
- формат: 1:1 / 16:9 / 9:16;
- длительность: 5 / 10 / 15 секунд;
- 8 / 12 / 16 steps;
- фиксированные 24 FPS;
- Seed: Auto (`-1`) или `0..4294967295`;
- prompt до 16 000 символов;
- First Frame / Last Frame;
- reusable Character / Location / «Прочее» presets;
- кнопка копирования в правом верхнем углу панели «Пресеты» собирает **только выбранные** Character / Location / Misc в текст для ChatGPT: имена, описания/промпты, названия изображений-референсов, категории и состояние голоса (включая `speech_policy: silent`); изображения и аудио нужно прикладывать к ChatGPT отдельно;
- исходные названия новых загружаемых референсов сохраняются в SQLite; для ранее загруженных изображений, чьи исходные имена не хранились, экспорт честно указывает, что название неизвестно;
- Character: 1–4 appearance refs, описание и optional voice reference; при редактировании новые изображения заменяют старый appearance-набор;
- Location: 1–4 environment refs + сохранённый prompt;
- Misc: reusable semantic refs по категориям object / gear / vehicle / creature / environment / visual trait / pose-action / style;
- ordinary H3 Audio toggle;
- master-track workflow прямо в той же форме.

Режим выбирается backend автоматически:

- без visual refs -> Frames / FL2VA;
- Character / Location / Misc -> Ref2VA;
- semantic preset + First/Last -> Ref2VA + native exact Timeline Guides; для Character endpoint-кадры задают текущую одежду/аксессуары/состояние, а сохранённый Character работает как identity reference;
- master track без visual input -> обычная генерация + optional final mux;
- master track + First/Last или semantic preset -> Digital Human с driving audio;
- First/Last в Digital Human режиме применяются отдельно как native exact Timeline Guides.

### Prompt / локальный ИИ

- Magic Wand переписывает обычный запрос в canonical MiniMax H3 prompt;
- FORMAT LOCK + few-shot примеры для shots, dialogue, singing, First/Last и driving audio;
- exact dialogue/lyrics сохраняются через stable `(Sx)` + `<d>[Language] ...</d>`;
- для каждого выбранного Character backend вычисляет `speech_policy`: красный/muted динамик или отсутствие сохранённого голоса = `silent`; Gemma описывает молчание естественным языком и не выводит внутренний маркер;
- Character с активным голосом имеет `explicit_dialogue_only`: voice reference не разрешает Gemma придумывать реплики без явного запроса пользователя;
- «Промт пользователя» — persistent per-user инструкция, общая для Chat и Magic Wand;
- локальная Gemma4 26B A4B Heretic Q4_K_M;
- 128k context;
- Thinking toggle;
- copy-ready prompt/code/JSON/shell/config блоки в чате получают отдельную кнопку копирования;
- LLM получает глубокие metadata только отмеченных справа Character/Location/Misc; неотмеченные presets вообще не сериализуются в её context.

### Состояние формы

В per-user localStorage сохраняются все восстанавливаемые настройки:

- prompt;
- quality / ratio / duration / steps / seed;
- H3 Audio;
- master-track mode;
- выбранный сохранённый track и позиция waveform;
- embed-track / scene-sound;
- selected Character / Location / Misc;
- muted Character voices;
- активная preset-вкладка;
- chat history, user prompt, editor project и другие workspace-specific настройки.

Browser security не позволяет после reload восстановить локальный `File`, выбранный напрямую с диска: First/Last и незагруженный audio-файл нужно выбрать заново. Сохранённый master track восстанавливается.

### Библиотека / очередь / монтаж / система

- per-user библиотека готовых MP4;
- просмотр, download, delete, извлечение Start/Final PNG;
- rolling queue последних задач: Cancel / Retry / Result;
- две H3 GPU lanes: перед каждой генерацией пользователь вручную выбирает свободную RTX3090 или RTX2080;
- failed-job Retry сохраняет нужные temporary inputs; удаление/prune очищают их;
- FFmpeg editor: sequential video timeline, reorder, trim, split, per-clip volume, fade in/out, one Music track, JSON project save/open, export to Library;
- «Исправить»: четыре режима — H3-перегенерация выделенного фрагмента (0,2–15 сек), замена объекта по маске через H3 Fun ControlNet Union, AI-генерация звука/голоса и склейка двух видео. В «Склейке» пользователь задаёт конец сохраняемой части A и начало сохраняемой части B точным числом, перетаскиванием границ таймлайна или кнопками под плеером; всё после границы A и до границы B отрезается. Для AI-перехода (0,1–15 сек) используется **FL2VA First/Last Frame**: FFmpeg извлекает только последний сохранённый кадр A и первый сохранённый кадр B, H3 получает ровно две PNG-картинки и генерирует между ними переход, **без видеореференсов и аудиореференсов источников**. Латент выбирается по сетке H3 `5+17k` на 24 FPS; короткий переход ретаймится из минимальных ~5 сек нативной генерации до выбранной длительности. При переходе **0 сек** создаётся обычная жёсткая склейка исходных отрезков через FFmpeg в CPU-очереди без резервирования GPU/вызова H3; промпт, шаги и генерация звука не применяются. Промпт для AI явно запрещает речь, вокал и движение губ, и сервер усиливает этот запрет независимо от редактируемого текста; это запрет-просьба к модели, а не абсолютная гарантия тишины. Для положительной длины доступны 480p/720p/1080p, формат (авто/1:1/16:9/9:16), 8/12/16 шагов, seed и генерация звука. FFmpeg подготавливает опорные картинки и собирает ролик; AI генерирует сам переход. Прочие режимы используют Ref2VA; для «Объекта» нужен `H3_CONTROLNET_MODEL_PATCH`. AI-задачи отправляются на выбранную GPU, CPU-склейка не занимает GPU; статусы и результат видны в Библиотеке. Экспериментальные ограничения: длинные переходы и 720p/1080p требуют больше VRAM, короткие ретаймленные переходы могут выглядеть резкими, модель не гарантирует сохранение лиц и отсутствие слов;
- У «Склейки» есть **15 авторских пресетов промптов** в трёх категориях: «7 Days to Die» (пыль, баррикада, тень заражённого, искры, руины), «Кинематографичные» (пролёт, whip pan, match-on-shape, вертикаль, оптический блик) и «Простые» (наплыв, панорама, зум, foreground occlusion, наклон через небо/потолок). Каждый содержит собственную постановку визуального перехода и синхронизированные звуковые эффекты, при этом `non_diegetic_music: N/A` и `speech_policy: silent` исключают музыку и речь из запроса. Выпадающий список заменил кнопку сброса: выбор сразу подставляет полный H3-промпт, ручные правки превращают его в сохраняемый «Мой промпт»; старый пользовательский текст переносится из localStorage. Сервер сохраняет общие гарантии исходных/конечных кадров и запреты на музыку/голос, но **не навязывает конкретный пролёт**, чтобы не мешать простым и атмосферным пресетам. Результат зависит от возможностей H3, строгой фильтрации звука нет.
- системный экран: GPU/VRAM/load/temp, Gemma target/status, оба ComfyUI, RAM/CPU/disk, queue counts и графики;
- мобильные drawers для навигации и Presets.

### 3D-модели / LATO.2

Добавлена отдельная вкладка **3D-модели** для локальной генерации LowPoly-геометрии из готовых GLB. Пользователь загружает исходный GLB, выбирает 200–5000 вершин, seed и свободную RTX3090 или RTX2080. Работает через ComfyUI `LATO2Remesh` на существующих GPU lanes и общих бронированиях с H3/Gemma. Результаты скачиваются из **отдельной per-user библиотеки GLB**; MP4 и видео-монтаж не затрагиваются.

Добавлен второй режим Image → LowPoly на оригинальной LATO.2 (отдельное окружение, RTX3090). Multi-View и text-to-3D не входят в текущий объём. Автоматической текстуризации, скелета и риггинга нет. **GLB → LowPoly требует ComfyUI-LATO2; Image → LowPoly требует отдельно установленную оригинальную LATO.2.** Полные команды и проверка: [docs/LOWPOLY_ASSET_PIPELINE.md](docs/LOWPOLY_ASSET_PIPELINE.md). Сам сервер после коммита ещё не тестировался.

### Архитектура frontend

Текущий frontend структурирован, а не собран в legacy-монолит:

```text
app/templates/v2.html
app/templates/v2/layout/
app/templates/v2/components/
app/templates/v2/views/

app/static/v2/css/
app/static/v2/css/workspaces/
app/static/v2/js/
app/static/v2/js/workspaces/
```

Legacy `app/templates/index.html`, `app/static/app.js`, `app/static/app.css` и `app/static/assistant.js` удалены.

Подробная структура: [docs/v2/FRONTEND_STRUCTURE.md](docs/v2/FRONTEND_STRUCTURE.md).

### Machine-readable guides

- внешний/копируемый H3 guide: `/static/h3-prompting-guide-ai.txt`;
- site context для внешнего ChatGPT: `/static/v2-chatgpt-site-guide.txt`;
- служебная инструкция Gemma: `app/static/assistant_context/service_ru.txt`; три старых гайда больше не загружаются автоматически.
- служебный и пользовательский промты редактируются в полноэкранных модалках, настройки сохраняются в браузере по пользователю.

## Ожидаемая структура на Ubuntu

Проект рассчитан на уже настроенную машину:

- ComfyUI: `/opt/ai/ComfyUI`
- RTX3090 24 GB + RTX2080 mod 22 GB / NVIDIA driver уже доступны
- FFmpeg установлен

Рекомендуемый путь проекта:

```text
/opt/ai/aivideosite
```

## Установка

```bash
cd /opt/ai
git clone https://github.com/OpenFunRus/aivideosite.git
cd aivideosite

python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -r requirements.txt

cp .env.example .env
```

### Подготовка встроенных голосов Qwen3-TTS

V2 Character поддерживает 16 встроенных голосовых пресетов: 8 мужских и 8 женских. Они не грузят TTS-модель во время обычной работы сайта: один раз создаются локальные русские WAV и затем используются как обычные H3 voice references.

Запускайте в момент, когда хотя бы на одной GPU достаточно свободной VRAM:

```bash
cd /opt/ai/aivideosite
bash scripts/setup_voice_presets.sh
```

По умолчанию скрипт использует `VOICE_PRESET_GPU=auto`: через `nvidia-smi` выбирает GPU с максимальным объёмом свободной VRAM и не запускает VoiceDesign, если свободно меньше 7000 MiB.

Для принудительного выбора карты:

```bash
VOICE_PRESET_GPU=1 bash scripts/setup_voice_presets.sh
```

Скрипт создаёт изолированный runtime и кеш только внутри `data/`. ComfyUI venv не изменяется. После генерации должны быть доступны 16 файлов `data/voice_presets/*.wav`. Формат samples сейчас только русский: `«Привет, это мой голос.»`. Старые двуязычные WAV автоматически перегенерируются один раз; уже актуальные русские samples повторный запуск пропускает по version-sidecar.


Пользователи конфигурируются без жёсткого лимита «три профиля».

Поддерживаются:

- `SITE_USERS_JSON` с произвольным list/dict пользователей;
- `SITE_USER<N>_PASSWORD` + optional `SITE_USER<N>_ID` / `SITE_USER<N>_NAME` (N=1..100);
- локальный `data/.site_users.json`, включая старый формат `user1/user2/user3`.

Если ничего не настроено и файла ещё нет, первый запуск по-прежнему создаёт три уникальных шестизначных профиля. Файл получает права `0600`.

```bash
cat /opt/ai/aivideosite/data/.site_users.json
```

Чтобы расширить существующие три профиля до пяти, откройте `/opt/ai/aivideosite/.env` и добавьте две записи (замените значения паролей на собственные уникальные пароли):

```dotenv
SITE_USER4_ID=user4
SITE_USER4_NAME=Монтажёр
SITE_USER4_PASSWORD=ЗАМЕНИТЕ_НА_УНИКАЛЬНЫЙ_ПАРОЛЬ_4
SITE_USER5_ID=user5
SITE_USER5_NAME=Оператор
SITE_USER5_PASSWORD=ЗАМЕНИТЕ_НА_УНИКАЛЬНЫЙ_ПАРОЛЬ_5
```

Профили `user1`, `user2`, `user3` из `data/.site_users.json` сохранятся, их пароли не изменятся. ID должны быть уникальными; у каждого пользователя должен быть собственный, отличный от остальных пароль. Пустые `SITE_USER<N>_PASSWORD` пропускаются. Фактический список пользователей считывается при запуске приложения; после сохранения `.env` выполните:

```bash
sudo systemctl restart aivideosite.service
```

Если уже задана переменная `SITE_USERS_JSON`, она имеет приоритет над `SITE_USER<N>_*`: добавьте четвёртый и пятый профили прямо в JSON или удалите `SITE_USERS_JSON`, чтобы использовать нумерованные записи. Пример альтернативного формата:

```dotenv
SITE_USERS_JSON=[{"id":"user1","label":"OpenFun","password":"ПАРОЛЬ_1"},{"id":"user2","label":"Пользователь 2","password":"ПАРОЛЬ_2"},{"id":"user3","label":"Пользователь 3","password":"ПАРОЛЬ_3"},{"id":"user4","label":"Монтажёр","password":"ПАРОЛЬ_4"},{"id":"user5","label":"Оператор","password":"ПАРОЛЬ_5"}]
```

Не публикуйте рабочий `.env` и `data/.site_users.json` в GitHub; реальные пароли должны оставаться только на сервере. Старый `SITE_PASSWORD` больше не используется.

При `SESSION_SECRET=auto` приложение само создаёт случайный постоянный ключ в `data/.session_secret`. Проект рассчитан на локальную сеть и HTTP по IP:port.

### Первый ручной запуск

Primary H3 ComfyUI слушает `0.0.0.0:8188` на RTX3090, secondary H3 ComfyUI — `0.0.0.0:8189` на RTX2080; внутри сайта используются localhost URL `127.0.0.1:8188/8189`, а из LAN оба UI доступны по IP VM.

```bash
source /opt/ai/aivideosite/.venv/bin/activate
cd /opt/ai/aivideosite
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

Открыть:

```text
http://IP_ВМ:8000
```

### Фоновая работа через systemd

После проверки ручного запуска:

```bash
sudo cp systemd/comfyui.service /etc/systemd/system/comfyui.service
sudo cp systemd/comfyui-secondary.service /etc/systemd/system/comfyui-secondary.service
sudo cp systemd/aivideosite.service /etc/systemd/system/aivideosite.service

sudo systemctl daemon-reload
sudo systemctl enable --now comfyui.service
sudo systemctl enable --now comfyui-secondary.service
sudo systemctl enable --now aivideosite.service
```

Проверка:

```bash
systemctl status comfyui --no-pager
systemctl status comfyui-secondary --no-pager
systemctl status aivideosite --no-pager
```

Логи:

```bash
journalctl -u comfyui -f
journalctl -u comfyui-secondary -f
journalctl -u aivideosite -f
```

Если UFW включён:

```bash
sudo ufw allow 8000/tcp
```

## Важные настройки .env

Оба backend используют один и тот же H3-профиль и общие файлы моделей на диске. Primary закреплён за RTX3090, secondary — за RTX2080 mod 22 GB:

```text
H3_FL2VA_MODEL=minimax_h3_fl2va_pruned_int8_convrot.safetensors
H3_REF2VA_MODEL=minimax_h3_ref2va_pruned_int8_convrot.safetensors
H3_TEXT_ENCODER=qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors
H3_VIDEO_VAE=minimax_h3_video_vae_fp16.safetensors
H3_AUDIO_VAE=minimax_h3_audio_vae_fp32.safetensors
H3_TURBO_LORA=minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors
H3_REF_TURBO_LORA=minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors
H3_CONTROLNET_MODEL_PATCH=minimax_h3_fun_controlnet_union_pruned_int8_convrot.safetensors
```

Если файл модели называется иначе, достаточно изменить `.env`, код трогать не нужно. FL2VA и Ref2VA передаются в EasyLoader раздельно, поэтому отсутствие нового Ref2VA checkpoint не ломает старые FL2VA-задачи; Ref2VA начнёт работать после установки указанного checkpoint. Для 4-step Ref Turbo отдельно нужен Ref2V Turbo LoRA. ControlNet требует отдельный model patch в ComfyUI `models/model_patches`. Модели приложение само не скачивает.

### Шаги, FPS и разрешения

UI/API используют прямые параметры:

- `steps`: 6–24, шаг 2;
- `fps`: 6–32, шаг 1;
- для новых FL2VA-задач 8 шагов автоматически включают FL Turbo LoRA;
- остальные новые FL2VA значения используют Base;
- Ref2VA / Timeline / Digital Human в диапазоне 6–24 используют Base;
- старые queued jobs с `profile=steps4/steps8/...` продолжают поддерживаться внутри ComfyUI-адаптера.

UI позволяет выбрать все aspect ratio, которые поддерживает текущий MiniMaxH3Easy node: `1:1`, `2:3`, `3:2`, `3:4`, `4:3`, `9:16`, `16:9`, `21:9`. Для каждого ratio классы 360p/480p/720p/1080p строятся на сетке ×32 с округлением вверх. В 1:1 дополнительно доступен 256×256 test. 21:9 1080-class шире 2048 px, поэтому API допускает стороны до 3072 px; этот режим требует отдельной проверки VRAM.

## Гайд по промптам MiniMax H3

В верхней левой части интерфейса есть кнопка `Гайд`. Она открывает полноэкранную инструкцию именно под текущий сайт:

- FL2VA: T2V / First / Last / First+Last;
- Ref2VA six-field prompt: `subject_definitions`, `summary`, `retention_analysis`, `detailed_description`, `overall_soundscape`, `non_diegetic_music`;
- `<Subject N>`, `<Picture N>`, `<Video N>`, `<Audio N>`;
- Characters и saved voice references;
- roles / visual retention / audio retention;
- reference generation, semantic storyboard guidance, video editing и continuation;
- exact Timeline Guides через native `MiniMaxH3AddGuide`;
- ControlNet Union: Canny/Pose/Depth/HED/MLSD/inpaint;
- Digital Human;
- shots, тайминги, camera, dialogue `<d>`, H3 native audio и concrete exclusions;
- чёткое различие: обычный Ref2VA storyboard Picture — semantic reference, а Timeline Guide — точный `frame_idx` anchor.

Для агентов/локальных нейронок есть чистые тексты без UI:

```text
/static/h3-prompting-guide-ai.txt
```

В модалке есть кнопка `Ссылка для нейронки`, копирование абсолютного URL и отдельный copy-paste блок для ChatGPT. Machine guide теперь описывает все реально подключённые режимы: FL2VA, Ref2VA, exact Timeline Guides, Characters, video/audio references, Digital Human и ControlNet Union.

## Пользователи и изоляция данных

Авторизация остаётся password-only: введённый пароль однозначно определяет один из трёх профилей. Отдельное имя пользователя вводить не нужно.

Изоляция:

- jobs/история фильтруются по `owner_id`;
- media/library фильтруются по `owner_id`;
- просмотр/download/delete/audio/editor не позволяют обращаться к чужому `media_id`;
- cancel/retry/delete не позволяют обращаться к чужому `job_id`;
- localStorage браузера также разделён по пользователям, поэтому prompt/seed/последняя вкладка не переходят между профилями;
- Characters фильтруются по `owner_id`, их preview endpoint также проверяет владельца;
- Character нельзя удалить, пока его файлы используются queued/running задачей;
- существующие до миграции jobs/media автоматически принадлежат `user1`.

GPU и worker общие, но карта для каждой новой видеогенерации выбирается пользователем в live-модалке. Занятая генерацией, ручной ComfyUI-задачей или текущим ответом Gemma карта недоступна. Пользователь видит только свои задачи, но состояние занятости GPU глобальное для всех пользователей.

## Фоновый запуск и GPU

Сайт запускается строго с одним Uvicorn worker. Внутри приложения работают две независимые H3 GPU-линии, но автоматического выбора карты больше нет: при нажатии «Сгенерировать видео» открывается live-модалка RTX3090 / RTX2080, и сервер атомарно резервирует выбранную свободную карту до завершения задачи. Gemma не работает на CPU: при первом запросе она берёт свободную карту с приоритетом RTX2080 → RTX3090. После ответа llama-server остаётся загруженным, но GPU доступна для новой задачи. Следующий запрос повторно использует эту модель; генерация на той же карте сначала выгружает простаивающую Gemma, а на другой карте не затрагивает её. Если обе карты заняты видео, ответ Gemma не запускается. FFmpeg/монтаж остаются на отдельной CPU-линии. Вкладки «Очередь» в интерфейсе больше нет: состояние GPU и задачи пользователя видны в «Библиотеке».

Задачи сохраняются в SQLite. Если сервис перезапустить, незавершённая задача снова попадает в очередь.

## Данные

Runtime-файлы не коммитятся:

```text
data/aivideosite.db
data/uploads/
data/library/
data/characters/
data/tmp/
```

Оригинальные и производные ролики хранятся отдельно. Операции с аудио и монтаж не перезаписывают исходник.

## H3 References / Timeline / ControlNet — runtime-файлы и staging

- Character originals живут в `data/characters/<owner>/<character_id>/` и не удаляются после генерации.
- Direct reference uploads живут в `data/uploads/` до успешного завершения или удаления задачи, чтобы Retry мог повторить failed job.
- Перед Ref2VA/Timeline/ControlNet запуском сайт копирует нужные image/video/audio в `COMFYUI_INPUT_DIR/aivideosite/<job_id>/`; каталог создаётся лениво только для такой задачи и всегда удаляется в `finally` после success/error/cancel.
- В metadata готового ролика сохраняются generation mode, task, reference map, Timeline guide times, sanitized ControlNet settings, ref image size, actual prompt, user prompt и GPU backend.
- План этапа и ручных проверок: `docs/H3_REFERENCES_CHARACTERS_PLAN.md`.

## Требования для новых H3 controls

- Для Ref2VA нужен актуальный `ComfyUI-MiniMaxH3-Easy` и Ref2VA checkpoint.
- Exact Timeline Guides используют native `MiniMaxH3AddGuide` и требуют ComfyUI 0.34+.
- Fun ControlNet Union v1 использует native `ModelPatchLoader` + `MiniMaxH3FunControlNetApply` и требует ComfyUI 0.35+.
- Текущий default намеренно использует Union v1 patch; Union 2.0 не включён автоматически и требует отдельного обновления/проверки более нового ComfyUI.
- Canny Auto строится сайтом через встроенный ComfyUI Canny. Для Pose/Depth/HED/MLSD загружается уже подготовленное control video; сайт не выдаёт обычное RGB-видео за эти control representations.
- Inpaint требует source video и чёрно-белое mask video; белая область маски регенерируется.

## Библиотека и обычная генерация с выбором проходов

- Одна кнопка «Сгенерировать видео»: выбор GPU, затем переход в Библиотеку. На форме доступны **8, 12 или 16** проходов.
- Результат — обычный конечный MP4 после полного Video VAE, а при включённой опции «Генерировать звук» — и полного Audio VAE. Tiny VAE, промежуточные кадры, отдельный тестовый режим и пауза больше не используются.
- Карточка показывает анимацию, процент, этап, GPU и реальное время **с момента постановки задачи после выбора GPU**, включая очередь, загрузку модели, проходы, декодирование и работу со звуком. Таймер сразу стартует с 00:01. После завершения появляется готовый ролик; при отмене рабочая карточка исчезает. В проигрывателе под видео отображаются время запуска и полная длительность генерации.
- 8 проходов быстрее, 12 — сбалансированный вариант, 16 — более долгий. При изменении числа проходов изображение и звук могут заметно измениться даже с тем же Seed.

Для надёжного повторного запуска с тем же Seed на Ubuntu нужен только лёгкий узел против кэширования ComfyUI:

```bash
cd /opt/ai/aivideosite
bash scripts/setup_h3_run_nonce.sh
```

После первой установки узла, **когда обе видеокарты свободны**, перезапустите ComfyUI:

```bash
sudo systemctl restart comfyui.service comfyui-secondary.service
```

`AIVideoRunNonce` добавляет уникальный `job_id` в граф, чтобы повторение Seed запускало новое семплирование, а не возвращало результат кэша. Seed не изменяется. Если узел уже установлен, повторная установка/перезапуск ComfyUI не нужны. После обновления кода сайта перезапустите `aivideosite.service` на свободных GPU.

**Ограничения:** тест с одним числом проходов не гарантирует такой же видеоряд и звук при другом числе проходов. Продолжения между разными числами проходов нет. Реальная работа MiniMax H3 на RTX 3090/2080 проверяется на Ubuntu.

## Безопасность

Это LAN-инструмент без HTTPS. Авторизация использует три независимых парольных профиля и подписанную HttpOnly-сессию с автоматически сгенерированным локальным ключом. Не пробрасывайте порт 8000 напрямую в публичный интернет без HTTPS, сетевого ACL/VPN и смены стартового пароля.
