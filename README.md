# MicroSIP-style softphone (Python + pjsua2)

SIP-софтфон с GUI (tkinter): звонки, несколько аккаунтов, контакты, чат, запись разговоров, DND, автоответ. REST API для управления (passive и active/TR-069 стиль).

## Требования

- Python 3.6+
- **pjsua2** — Python-биндинги PJSIP (сборка из pjproject или готовый wheel)
- **Pillow** (PIL) — иконки/изображения
- **TinyDB** — хранение контактов, истории звонков, чатов
- **pystray** (опционально) — иконка в трее и сворачивание в трей

## Установка зависимостей

```bash
pip install Pillow tinydb pystray
```

pjsua2 устанавливается отдельно (сборка из pjproject). **Чтобы работало видео:** см. [docs/BUILD_VIDEO.md](docs/BUILD_VIDEO.md).

## Запуск

```bash
python application.py
```

При первом запуске настройте SIP-аккаунт через интерфейс (Settings и т.п.). Конфиг сохраняется в `config.conf`.

## Сборка exe

Сборка одного исполняемого файла (PyInstaller): см. [docs/BUILD_EXE.md](docs/BUILD_EXE.md). Из корня проекта: `pyinstaller build_exe.spec` → exe в `dist/PyPjPhone.exe`.

## REST API

Опционально. Настройка — файл `api_config.json` в каталоге программы (см. `api_config.json.example`).

- **Passive mode** — софтфон поднимает HTTP-сервер, внешние системы шлют команды (GET/POST).
- **Active mode** — софтфон сам опрашивает заданный URL и выполняет возвращённые команды (TR-069-стиль).

Подробное описание эндпоинтов и событий — в `rest_api.py` (docstring в начале файла). Тесты API: каталог `test/`, см. `test/README.md`.

## Конфигурация API (пример)

Скопируйте `api_config.json.example` в `api_config.json` и при необходимости измените порт, URL и token.

## Лицензия

Уточните у правообладателя. Для публичного релиза добавьте файл LICENSE.

## Чеклист релиза

См. [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md).
