# PyPjPhone

SIP-софтфон в стиле MicroSIP на Python: GUI на tkinter поверх [PJSIP](https://www.pjsip.org/) (pjsua2).

- звонки, несколько аккаунтов, hold/unhold, transfer, локальная конференция;
- видеозвонки (встраивание SDL-окна);
- контакты, история звонков, быстрый набор с BLF/presence;
- чат (SIP MESSAGE);
- запись разговоров, DND, автоответ, DTMF (RFC 2833 / SIP INFO / inband), DTMF-последовательности после соединения (`номер,(900)9,8`);
- сворачивание в трей (pystray);
- REST API: passive (HTTP-сервер) и active (опрос URL в стиле TR-069).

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
| Windows (с ffmpeg) | `_pjsua2_2.14_ffmpeg.pyd` — переименуйте в `_pjsua2.pyd` | 2.14.1 |
| Linux x86_64 | `_pjsua2.so`, `lib/*.so*` (`installLibs.sh`) | 2.11.1 |

Linux-сборка старая: она не совпадает с `pjsua2.py` (2.14) и требует OpenSSL 1.1 (`libcrypto.so.1.1`), которого нет в свежих дистрибутивах. На Linux надёжнее собрать pjsua2 из pjproject самостоятельно. Сборка под Windows описана в [docs/Compile_pjsua2_windows.md](docs/Compile_pjsua2_windows.md).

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
test/               ручные скрипты проверки REST API, см. test/README.md
```

`PhoneMain` собирается из миксинов: `class PhoneMain(VideoMixin, CallsMixin, ..., tk.Tk)`. Миксины не имеют своего `__init__` — всё состояние создаётся в `PhoneMain.__init__`.

**Потоки.** pjsua2 работает в главном потоке (`mainThreadOnly = True`), события обрабатываются таймером `_onTimer`. HTTP-сервер REST API живёт в отдельном потоке и передаёт команды в главный через очередь `_api_queue`.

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

> **Безопасность.** По умолчанию сервер слушает только `127.0.0.1`. Без токена любой локальный процесс может управлять софтфоном — задайте `token` (заголовок `X-API-Token` или `?token=`). Не открывайте порт наружу без токена.

## Хранение данных

`config.conf` (включая SIP-пароли) и `db/*.json` хранятся **в открытом виде** и исключены из git через `.gitignore`. Записи разговоров — в `Rec/`.

## Лицензия

[GNU GPL v2](LICENSE). Проект вырос из демо-приложения pjsua Python GUI (Teluu Inc., GPL v2) и использует PJSIP.
