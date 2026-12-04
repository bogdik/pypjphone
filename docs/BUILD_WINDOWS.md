# Сборка pjsua2 под Windows (32-bit)

Эта инструкция повторяет сборку `_pjsua2.pyd` из репозитория: pjproject 2.14.1, Win32, Release, Python 3.14 32-bit. В модуле есть видео (DirectShow-камеры, SDL2-окна, H.264 через OpenH264, VP8 через libvpx) и кодеки Opus, G.729 (bcg729), GSM, а также TLS/SRTP через OpenSSL 3.

Сборка идёт так: берём официальный pjproject и кладём **поверх** него файлы из [`windows/overlay/`](../windows/overlay/). Их структура повторяет дерево pjproject. Сторонние библиотеки скачиваются отдельно в `C:\pjproject\third_party\`.

> Все пути ниже, а также пути внутри проектов оверлея, рассчитаны на `C:\pjproject`, `C:\CMake`, `C:\OpenSSL-Win32` и `C:\Program Files (x86)\Python314-32`. Проще всего ставить всё именно туда.

## 1. Инструменты

| Что | Версия | Куда |
|-----|--------|------|
| Visual Studio 2015 (Community подойдёт) с компонентом **Windows 8.1 SDK** | toolset v140 | по умолчанию |
| CMake (i386) | 3.x или 4.x | `C:\CMake`, добавить в PATH |
| Python **32-bit** | 3.14 | `C:\Program Files (x86)\Python314-32` |
| OpenSSL для Win32 ([slproweb](https://slproweb.com/products/Win32OpenSSL.html), полный, не Light) | 3.x | `C:\OpenSSL-Win32` |
| SWIG ([swigwin](https://sourceforge.net/projects/swig/files/swigwin/)) | **4.4.1** | `swig.exe` и папку `Lib` положить в `C:\CMake\bin` |
| YASM ([1.3.0 win32](https://github.com/yasm/yasm/releases/tag/v1.3.0)) | 1.3.0 | переименовать в `yasm.exe`, положить в `C:\CMake\bin` |
| MSYS2 (нужен только для сборки libvpx и OpenH264) | — | по умолчанию |

Разрядность Python, OpenSSL и всей сборки должна совпадать: везде Win32 (x86). 64-битный Python не загрузит 32-битный `.pyd`.

Именно SWIG 4.4.1 нужен для того, чтобы `pjsua2.py` совпал с тем, что лежит в репозитории. На SWIG 4.2.0 обёртка не компилируется из-за ошибки в итераторах `std::map`.

## 2. pjproject

1. Скачать [pjproject 2.14.1](https://github.com/pjsip/pjproject/archive/refs/tags/2.14.1.zip) и распаковать в `C:\pjproject`, так чтобы получился `C:\pjproject\pjproject-vs14.sln`.
2. Скопировать содержимое `windows\overlay\` из этого репозитория в `C:\pjproject` **с заменой**.

Что меняет оверлей:

| Файл | Зачем |
|------|-------|
| `pjlib/include/pj/config_site.h` | включает видео, SDL, DirectShow, OpenH264, VPX, Opus, bcg729, GSM, SSL, SRTP, libyuv (в конце файла) |
| `pjproject-vs14.sln` | решение VS2015 с проектами `libbcg729codec`, `libopuscodec`, `libvpx`; проект `samples` переименован в `swig_python_pjsua2` |
| `pjsip-apps/build/samples.vcxproj` | теперь это DLL `swig_python_pjsua2` с расширением `.pyd`, пути к Python, OpenSSL и сторонним библиотекам |
| `pjsip-apps/src/swig/genSwigAndFix.bat` | копирует заголовки OpenSSL/SDL2/ffmpeg, генерирует обёртку SWIG и патчит `opus.c` и `pjmedia_codec.vcxproj` |
| `third_party/opus-1.3.1/win32/VS2015/opus.vcxproj` | проект `libopuscodec` с GUID из решения и именем `libopuscodec--Win32-vc-Release.lib` |
| `third_party/bcg729/src/bcg729.vcxproj` | проект `libbcg729codec`, сгенерированный CMake (см. шаг 3.2) |
| `pjmedia/include/{opus,bcg729,vpx,wels}/` | заголовки кодеков, чтобы pjmedia их находил |

## 3. Сторонние библиотеки

Распакуйте каждую библиотеку в `C:\pjproject\third_party\` **до** копирования оверлея или скопируйте оверлей ещё раз после: часть его файлов лежит внутри этих папок.

Версии библиотек взяты из исходной рабочей папки, где собирался `_pjsua2.pyd`. Команды сборки OpenH264 и libvpx (3.4, 3.5) восстановлены по их `config.log` и официальной документации: при первой сборке сверяйтесь с README самих библиотек.

### 3.1 Opus 1.3.1

Скачать [opus-1.3.1.tar.gz](https://archive.mozilla.org/pub/opus/opus-1.3.1.tar.gz) и распаковать в `third_party\opus-1.3.1`. Отдельно собирать не нужно: проект входит в решение и соберётся вместе с модулем.

### 3.2 bcg729 1.1.1 (G.729)

Скачать [bcg729 1.1.1](https://github.com/BelledonneCommunications/bcg729/archive/refs/tags/1.1.1.zip) и распаковать в `third_party\bcg729`. Затем сгенерировать проекты CMake в `build`:

```bat
cd C:\pjproject\third_party\bcg729
cmake -G "Visual Studio 14 2015" -A Win32 -S . -B build
```

Проект `src\bcg729.vcxproj` из оверлея ссылается на `build\` (там лежат `config.h` и служебные файлы CMake), поэтому этот шаг обязателен.

### 3.3 SDL2 2.32.10

Скачать `SDL2-devel-2.32.10-VC.zip` со страницы [релизов SDL](https://github.com/libsdl-org/SDL/releases/tag/release-2.32.10) и распаковать так, чтобы получились `third_party\SDL2\include\` и `third_party\SDL2\lib\x86\SDL2.lib`.

### 3.4 OpenH264 2.2.0

Нужна **статическая** `openh264.lib` для x86. Её нужно положить в `third_party\h264\openh264.lib`. Сборка из [исходников v2.2.0](https://github.com/cisco/openh264/archive/refs/tags/v2.2.0.zip) в MSYS2, запущенном из «Developer Command Prompt for VS2015» (нужен `nasm` в PATH):

```bash
make OS=msvc ARCH=i386 libraries
```

Заголовки (`codec/api/wels/*.h`) уже лежат в оверлее в `pjmedia/include/wels/`.

### 3.5 libvpx 1.11.0 (VP8)

Скачать [libvpx v1.11.0](https://github.com/webmproject/libvpx/archive/refs/tags/v1.11.0.tar.gz) и распаковать в `third_party\libvpx`. В MSYS2 (нужен `yasm` в PATH):

```bash
cd /c/pjproject/third_party/libvpx
./configure --target=x86-win32-vs15    # так была сконфигурирована сборка из репозитория; для одной VS2015 — x86-win32-vs14
make
```

`make` создаёт `vpx.sln` и собирает его. Возьмите статическую библиотеку из `Win32\Release\` (`vpxmd.lib`, с динамическим CRT `/MD`, как у pjproject) и положите её в `third_party\libvpx\lib\` под именем **`vpx.lib`**.

> **Ловушка.** pjproject 2.14 линкует `vpx.lib`, а 2.13 линковал `libvpx.lib`. Если положить библиотеку под старым именем, сборка упадёт на линковке с `LNK1104: cannot open file 'vpx.lib'`. Можно положить файл под обоими именами.

### 3.6 ffmpeg (не обязательно)

В `config_site.h` ffmpeg выключен (`PJMEDIA_HAS_FFMPEG 0`), вместо него H.264 даёт OpenH264. ffmpeg нужен только для варианта `_pjsua2_2.14_ffmpeg.pyd`. Тогда понадобится dev-сборка ffmpeg 4.4 для win32 в `third_party\ffmpeg\{include,lib,bin}`, а в `config_site.h` нужно выставить `PJMEDIA_HAS_FFMPEG 1` и `PJMEDIA_HAS_OPENH264_CODEC 0`. Все DLL из `ffmpeg\bin` (`avcodec-58.dll`, `avformat-58.dll` и другие) нужно положить рядом с программой.

## 4. Генерация обёртки SWIG

Запускать нужно **из папки скрипта**, потому что пути в нём относительные:

```bat
cd C:\pjproject\pjsip-apps\src\swig
genSwigAndFix.bat
```

Скрипт:
- копирует заголовки OpenSSL в `pjlib\include`, заголовки SDL2 в `pjmedia\include`, заголовки ffmpeg (если есть) в `pjlib\include`;
- генерирует `pjsua2_wrap.cxx`, `pjsua2_wrap.h` и `pjsua2.py`;
- в `opus.c` заменяет `libopus.a` на `libopuscodec--Win32-vc-Release.lib`;
- добавляет `BCG729_STATIC` в `pjmedia\build\pjmedia_codec.vcxproj`.

После правки `config_site.h` или смены версии pjproject скрипт нужно запустить заново.

## 5. Сборка в Visual Studio

1. Открыть `C:\pjproject\pjproject-vs14.sln`.
2. Сверху выбрать конфигурацию **Release** и платформу **Win32**.
3. В Solution Explorer выделить все проекты от `libacesclasses` до `swig_python_pjsua2` (клик, затем Shift+клик), открыть **Properties → General → Platform Toolset** и выбрать **Visual Studio 2015 (v140)**.
4. Правой кнопкой по `swig_python_pjsua2` выбрать **Build**.

Если Python стоит не в `C:\Program Files (x86)\Python314-32`, поправьте в свойствах `swig_python_pjsua2` пути **VC++ Directories → Include Directories** и **Library Directories**. Python другой версии потребует и другой `python3XX.lib`.

## 6. Результат

| Файл | Куда в программе |
|------|------------------|
| `C:\pjproject\pjsip-apps\lib\swig_python_pjsua2-i386-Win32-vc14-Release.pyd` | `_pjsua2.pyd` |
| `C:\pjproject\pjsip-apps\src\swig\pjsua2.py` | `pjsua2.py` |
| `third_party\SDL2\lib\x86\SDL2.dll` | `SDL2.dll` |
| `C:\OpenSSL-Win32\bin\libssl-3.dll`, `libcrypto-3.dll` | рядом с программой |

Проверка из папки программы:

```bat
python -c "import pjsua2 as pj; ep=pj.Endpoint(); ep.libCreate(); print(ep.libVersion().full)"
```

Должно напечатать `2.14.1`.

## Частые проблемы

| Симптом | Причина |
|---------|---------|
| `ImportError: DLL load failed` при `import pjsua2` | рядом нет `SDL2.dll`, `libssl-3.dll` или `libcrypto-3.dll`; либо Python 64-битный |
| `LNK1104: cannot open file 'vpx.lib'` | libvpx лежит под старым именем `libvpx.lib` (см. 3.5) |
| `LNK1104: ... libopus.a` | не запущен `genSwigAndFix.bat` (он патчит `opus.c`) |
| неразрешённые символы `bcg729...` с `__imp_` | нет `BCG729_STATIC`: снова запустить `genSwigAndFix.bat` |
| `cannot open include file 'openssl/ssl.h'` или `'SDL.h'` | скрипт запущен до распаковки OpenSSL/SDL2 или не из своей папки |
| ошибка про Windows SDK 8.1 | не установлен компонент «Windows 8.1 SDK» в VS2015 |
| `pjsua2.py` отличается от репозиторного | другая версия SWIG (нужна 4.4.1) |
