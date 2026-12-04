# PyPjPhone

[English](README.md) | **Русский**

SIP-софтфон в стиле MicroSIP на Python: GUI на tkinter поверх [PJSIP](https://www.pjsip.org/) (pjsua2).

- звонки, несколько аккаунтов, hold/unhold, transfer, локальная конференция;
- видеозвонки (встраивание SDL-окна);
- контакты, история звонков, быстрый набор с BLF/presence;
- чат (SIP MESSAGE);
- запись разговоров, DND, автоответ, DTMF (RFC 2833 / SIP INFO / inband), DTMF-последовательности после соединения (`номер,(900)9,8`);
- сворачивание в трей (pystray);
- REST API: passive (HTTP-сервер) и active (опрос URL в стиле TR-069).

| Номеронабиратель | Активный звонок | История | Контакты |
|:---:|:---:|:---:|:---:|
| ![Номеронабиратель](docs/screenshots/01_main.png) | ![Звонок](docs/screenshots/02_call.png) | ![История](docs/screenshots/03_history.png) | ![Контакты](docs/screenshots/04_contacts.png) |

<sub>Скриншоты сняты на Ubuntu 24.04 с pjsua2 2.14.1 из репозитория: тестовый аккаунт, звонок на локальный `pjsua` с автоответом.</sub>

## Требования

- Python 3.6+ (для Windows-сборки pjsua2 из репозитория — 32-bit Python той же версии, под которую собран `_pjsua2.pyd`)
- **pjsua2** — Python-биндинги PJSIP
- Pillow, TinyDB, pystray (опционально — без него закрытие окна сразу предлагает выход)

```bash
pip install -r requirements.txt
```

### pjsua2

В репозитории лежат готовые бинарники:

| Платформа | Файлы | Версия pjproject |
|-----------|-------|------------------|
| Windows | `pjsua2.py`, `_pjsua2.pyd`, `SDL2.dll`, `libssl-3.dll`, `libcrypto-3.dll` | 2.14.1 |
| Windows (с ffmpeg) | `_pjsua2_2.14_ffmpeg.pyd` — переименуйте в `_pjsua2.pyd`; нужны DLL ffmpeg 4.4 (`avcodec-58.dll` и др.), их в репозитории нет | 2.14.1 |
| Linux x86_64 | `pjsua2.py`, `_pjsua2.so` (pjproject слинкован статически) | 2.14.1 |

`pjsua2.py` общий для обеих платформ: Linux-модуль собран с теми же флагами SWIG, что и Windows.

**Linux.** `_pjsua2.so` собран под Ubuntu 24.04 и CPython 3.12 с видео (SDL2, ffmpeg, V4L2, H.264/VP8) и кодеками Opus, G.729, AMR. Системные библиотеки, которые ему нужны:

```bash
sudo apt install python3-tk python3-pil.imagetk libsdl2-2.0-0 libavcodec60 libswscale7 libavutil58 \
  libv4l-0t64 libopenh264-7 libvpx9 libopus0 libbcg729-0 libopencore-amrnb0 libopencore-amrwb0 \
  libvo-amrwbenc0 libasound2t64 libssl3t64
```

Для другого дистрибутива или версии Python соберите модуль сами: [docs/BUILD_LINUX.md](docs/BUILD_LINUX.md). Сборка под Windows: [docs/BUILD_WINDOWS.md](docs/BUILD_WINDOWS.md) (файлы для неё — в [windows/overlay/](windows/overlay/)).

## Запуск

```bash
python application.py
```

На Windows можно использовать `start.bat` (путь к Python задаётся переменной `PYEXE`).

При первом запуске добавьте SIP-аккаунт: **File → Add account..**. Настройки сохраняются в `config.conf`, данные — в `db/`.

## Структура проекта

```
application.py      точка входа; PhoneMain: построение UI, трей, конфиг, start()
phone/              части PhoneMain, вынесенные в миксины
  calls.py            набор номера, линии звонков, DTMF, отслеживание состояния
  controls.py         DND, автоответ, запись, громкость/mute, конференция
  video.py            видеоустройства, окна видео, встраивание SDL
  history.py          вкладка Calls (история)
  contacts.py         вкладка Contacts, импорт/экспорт CSV
  accounts.py         дерево аккаунтов и быстрого набора, контекстные меню
  api_calls.py        REST API: звонки и медиа
  api_accounts.py     REST API: аккаунты, buddies, presence
  api_data.py         REST API: история, контакты, чат
  dialogs.py          небольшие диалоги
  utils.py            функции без GUI (разбор номера с DTMF и т.п.)
  compat.py           опциональные зависимости (pystray, rest_api, dtmf_inband)
account.py, call.py, buddy.py, chat.py, endpoint.py   обёртки над классами pjsua2
settings.py, accountsetting.py, chatgui.py, log.py     окна настроек, чата, логов
rest_api.py, api_config.py                             REST API
paths.py, version.py                                   пути к данным, версия
tests/              юнит-тесты (без GUI и pjsua2)
windows/overlay/    файлы поверх pjproject для сборки pjsua2 под Windows
test/               ручные скрипты проверки REST API, см. test/README.md
```

`PhoneMain` собирается из миксинов: `class PhoneMain(VideoMixin, CallsMixin, ..., tk.Tk)`. Миксины не имеют своего `__init__` — всё состояние создаётся в `PhoneMain.__init__`.

**Потоки.** pjsua2 и Tk работают только в главном потоке (`mainThreadOnly = True`): события pjsua2 и состояние звонков обрабатываются таймерами `_onTimer` и `_callWatcherTick`. HTTP-сервер REST API и иконка в трее живут в своих потоках и передают вызовы в главный через очереди (`_api_queue`, `call_in_ui()`).

## Тесты

```bash
python -m unittest discover -s tests
```

## Сборка exe

`pyinstaller build_exe.spec` (или `build_exe.bat`) → `dist/PyPjPhone.exe`. Подробнее: [docs/BUILD_EXE.md](docs/BUILD_EXE.md).

## REST API

Включается в **Settings → REST API** или файлом `db/api_config.json` (образец — [db/api_config.json.example](db/api_config.json.example)).

- **Passive** — софтфон поднимает HTTP-сервер, внешние системы шлют команды (GET/POST).
- **Active** — софтфон сам опрашивает URL и выполняет полученные команды, события отправляет туда же POST-запросами.

Описание эндпоинтов и событий — в docstring в начале `rest_api.py`.

**Безопасность passive API:**
- **Токен обязателен.** Если он пуст, при запуске API генерируется случайный; его видно (и можно скопировать или заменить) в **Settings → REST API**. Передаётся заголовком `X-API-Token`, `Authorization: Bearer <token>` или параметром `?token=`.
- **POST — только с `Content-Type: application/json`** (иначе 415): так сайт, открытый в браузере, не может незаметно отправить команду софтфону.
- **Host.** При прослушивании `127.0.0.1` принимаются только запросы с `Host` = `127.0.0.1`/`localhost`/`[::1]` (защита от DNS rebinding).
- **CORS** (`Access-Control-Allow-Origin: *`) выключен. Включается галочкой **Allow calls from any web page** с подтверждением — только если API вызывает JavaScript вашей веб-страницы.
- По умолчанию сервер слушает только `127.0.0.1`. Открывая порт в сеть, учитывайте, что токен передаётся по HTTP без шифрования.

## Хранение данных

`config.conf` (включая SIP-пароли) и `db/*.json` хранятся **в открытом виде** и исключены из git через `.gitignore`. Записи разговоров — в `Rec/`.

**Логи.** `pypjphone.log` рядом с программой (ротация, до 4 файлов по 1 МБ): ошибки, исключения в колбэках pjsua2 и Tk, а также подавленные исключения (не чаще раза в минуту на одно место). Лог самой pjsua2 — `pygui.log`.

## Лицензия

[GNU GPL v2](LICENSE). Проект вырос из демо-приложения pjsua Python GUI (Teluu Inc., GPL v2) и использует PJSIP.
