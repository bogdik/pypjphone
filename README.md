# PyPjPhone

**English** | [Русский](README.ru.md)

A MicroSIP-style SIP softphone in Python: a tkinter GUI on top of [PJSIP](https://www.pjsip.org/) (pjsua2).

- calls, multiple accounts, hold/unhold, transfer, local conference;
- video calls (embedded SDL window);
- contacts, call history, speed dial with BLF/presence;
- chat (SIP MESSAGE);
- call recording, DND, auto-answer, DTMF (RFC 2833 / SIP INFO / inband), DTMF sequences after connect (`number,(900)9,8`);
- minimize to tray (pystray);
- REST API: passive (HTTP server) and active (TR-069-style URL polling).

| Dialpad | Active call | History | Contacts |
|:---:|:---:|:---:|:---:|
| ![Dialpad](docs/screenshots/01_main.png) | ![Call](docs/screenshots/02_call.png) | ![History](docs/screenshots/03_history.png) | ![Contacts](docs/screenshots/04_contacts.png) |

<sub>Screenshots taken on Ubuntu 24.04 with the pjsua2 2.14.1 build from this repository: a test account calling a local auto-answering `pjsua`.</sub>

## Requirements

- Python 3.6+ (the Windows pjsua2 build in this repository needs 32-bit Python of the same version `_pjsua2.pyd` was built for)
- **pjsua2**: the PJSIP Python bindings
- Pillow, TinyDB, pystray (optional: without it, closing the window offers to quit instead of minimizing to tray)

```bash
pip install -r requirements.txt
```

### pjsua2

Prebuilt binaries are included:

| Platform | Files | pjproject version |
|----------|-------|-------------------|
| Windows | `pjsua2.py`, `_pjsua2.pyd`, `SDL2.dll`, `libssl-3.dll`, `libcrypto-3.dll` | 2.14.1 |
| Windows (with ffmpeg) | `_pjsua2_2.14_ffmpeg.pyd`, rename it to `_pjsua2.pyd`; it needs the ffmpeg 4.4 DLLs (`avcodec-58.dll` etc.), which are not in the repository | 2.14.1 |
| Linux x86_64 | `pjsua2.py`, `_pjsua2.so` (pjproject linked statically) | 2.14.1 |

`pjsua2.py` is shared by both platforms: the Linux module is built with the same SWIG flags as the Windows one.

**Linux.** `_pjsua2.so` is built for Ubuntu 24.04 and CPython 3.12, with video (SDL2, ffmpeg, V4L2, H.264/VP8) and the Opus, G.729 and AMR codecs. It needs these system libraries:

```bash
sudo apt install python3-tk python3-pil.imagetk libsdl2-2.0-0 libavcodec60 libswscale7 libavutil58 \
  libv4l-0t64 libopenh264-7 libvpx9 libopus0 libbcg729-0 libopencore-amrnb0 libopencore-amrwb0 \
  libvo-amrwbenc0 libasound2t64 libssl3t64
```

For another distribution or Python version, build the module yourself: [docs/BUILD_LINUX.md](docs/BUILD_LINUX.md). Windows build: [docs/BUILD_WINDOWS.md](docs/BUILD_WINDOWS.md), with the files it needs in [windows/overlay/](windows/overlay/). Both guides are in Russian.

## Running

```bash
python application.py
```

On Windows you can use `start.bat` (set the Python path with the `PYEXE` variable).

On first run, add a SIP account via **File → Add account..**. Settings are saved to `config.conf`, data to `db/`.

## Project layout

```
application.py      entry point; PhoneMain: UI construction, tray, config, start()
phone/              parts of PhoneMain split out into mixins
  calls.py            dialing, call lines, DTMF, call state tracking
  controls.py         DND, auto-answer, recording, volume/mute, conference
  video.py            video devices, video windows, SDL embedding
  history.py          Calls tab (history)
  contacts.py         Contacts tab, CSV import/export
  accounts.py         account and speed-dial tree, context menus
  api_calls.py        REST API: calls and media
  api_accounts.py     REST API: accounts, buddies, presence
  api_data.py         REST API: history, contacts, chat
  dialogs.py          small dialogs
  utils.py            GUI-free helpers (number + DTMF parsing etc.)
  compat.py           optional dependencies (pystray, rest_api, dtmf_inband)
account.py, call.py, buddy.py, chat.py, endpoint.py   wrappers around pjsua2 classes
settings.py, accountsetting.py, chatgui.py, log.py     settings, chat and log windows
rest_api.py, api_config.py                             REST API
paths.py, version.py                                   data paths, version
tests/              unit tests (no GUI or pjsua2 needed)
windows/overlay/    files placed over pjproject to build pjsua2 on Windows
test/               manual REST API test scripts, see test/README.md
```

`PhoneMain` is assembled from mixins: `class PhoneMain(VideoMixin, CallsMixin, ..., tk.Tk)`. The mixins have no `__init__` of their own; all state is created in `PhoneMain.__init__`.

**Threads.** pjsua2 and Tk are used only from the main thread (`mainThreadOnly = True`): pjsua2 events and call state are handled by the `_onTimer` and `_callWatcherTick` timers. The REST API HTTP server and the tray icon run on their own threads and hand calls over to the main thread through queues (`_api_queue`, `call_in_ui()`).

## Tests

```bash
python -m unittest discover -s tests
```

## Building an exe

`pyinstaller build_exe.spec` (or `build_exe.bat`) produces `dist/PyPjPhone.exe`. Details (in Russian): [docs/BUILD_EXE.md](docs/BUILD_EXE.md).

## REST API

Enable it in **Settings → REST API** or with `db/api_config.json` (see the sample [db/api_config.json.example](db/api_config.json.example)).

- **Passive**: the softphone runs an HTTP server and external systems send it commands (GET/POST).
- **Active**: the softphone polls a URL, runs the commands it gets back, and POSTs events to the same URL.

Endpoints and events are described in the docstring at the top of `rest_api.py`.

**Passive API security:**
- **A token is required.** If it is empty, a random one is generated when the API starts; you can see, copy or replace it in **Settings → REST API**. Send it as the `X-API-Token` header, `Authorization: Bearer <token>`, or `?token=`.
- **POST requests must use `Content-Type: application/json`** (otherwise 415), so a web site open in the browser cannot silently send commands to the softphone.
- **Host.** When listening on `127.0.0.1`, only requests with `Host` set to `127.0.0.1`/`localhost`/`[::1]` are accepted (DNS rebinding protection).
- **CORS** (`Access-Control-Allow-Origin: *`) is off. It is enabled with the **Allow calls from any web page** checkbox after a confirmation, and only makes sense if your own web page calls the API from JavaScript.
- By default the server listens on `127.0.0.1` only. If you expose the port to the network, keep in mind that the token travels over plain HTTP.

## Data storage

`config.conf` (including SIP passwords) and `db/*.json` are stored **in plain text** and are excluded from git by `.gitignore`. Call recordings go to `Rec/`.

**Logs.** `pypjphone.log` next to the program (rotated, up to 4 files of 1 MB): errors, exceptions in pjsua2 and Tk callbacks, and suppressed exceptions (at most once a minute per place). pjsua2's own log is `pygui.log`.

## License

[GNU GPL v2](LICENSE). The project grew out of the pjsua Python GUI demo (Teluu Inc., GPL v2) and uses PJSIP.
