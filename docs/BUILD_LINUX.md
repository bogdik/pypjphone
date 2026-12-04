# Сборка pjsua2 под Linux

Так собран `_pjsua2.so` из репозитория (Ubuntu 24.04, CPython 3.12, pjproject 2.14.1).

## Зависимости

```bash
sudo apt install build-essential python3-dev pkg-config libasound2-dev libssl-dev \
  libsdl2-dev libavcodec-dev libavdevice-dev libavformat-dev libswscale-dev libavutil-dev \
  libv4l-dev libopenh264-dev libvpx-dev libopus-dev libbcg729-dev \
  libopencore-amrnb-dev libopencore-amrwb-dev libvo-amrwbenc-dev uuid-dev
```

SWIG нужен версии **4.2.1 или новее**: на 4.2.0 (Ubuntu 24.04) обёртка pjsua2 не компилируется из-за ошибки в итераторах `std::map`. Проще всего поставить SWIG из PyPI, той же версии, которой сгенерирован `pjsua2.py`:

```bash
python3 -m venv ~/pjbuild-venv
~/pjbuild-venv/bin/pip install setuptools swig==4.4.1
```

## Сборка

```bash
curl -L -o pjproject-2.14.1.tar.gz https://github.com/pjsip/pjproject/archive/refs/tags/2.14.1.tar.gz
tar xzf pjproject-2.14.1.tar.gz
cd pjproject-2.14.1
cp /path/to/pypjphone/docs/config_site_linux.h pjlib/include/pj/config_site.h

# -fPIC: статические библиотеки pjproject линкуются внутрь _pjsua2.so
# -DNDEBUG: Release, как у Windows-сборки (иначе assert в pjsua роняет процесс)
CFLAGS="-fPIC -O2 -DNDEBUG" CXXFLAGS="-fPIC -O2 -DNDEBUG" ./configure
make dep && make -j"$(nproc)"

cd pjsip-apps/src/swig/python
# Флаги SWIG как у Windows-сборки: с методами итераторов и с Opus API —
# тогда сгенерированный pjsua2.py совпадает с pjsua2.py из репозитория.
PATH=~/pjbuild-venv/bin:$PATH make PYTHON_EXE=~/pjbuild-venv/bin/python \
  USE_THREADS="-threads -DPJMEDIA_HAS_OPUS_CODEC=1"
```

Результат лежит в `build/lib.linux-x86_64-cpython-3XX/`. Скопируйте модуль в корень проекта под именем `_pjsua2.so` и уберите отладочные символы:

```bash
cp build/lib.*/_pjsua2.cpython-*.so /path/to/pypjphone/_pjsua2.so
strip --strip-unneeded /path/to/pypjphone/_pjsua2.so
```

Проверка: сгенерированный `build/lib.*/pjsua2.py` должен совпадать с `pjsua2.py` из репозитория (без учёта CRLF):

```bash
diff --strip-trailing-cr /path/to/pypjphone/pjsua2.py build/lib.*/pjsua2.py && echo OK
```

## Быстрая проверка звонка

В `pjsip-apps/bin/` собирается консольный `pjsua`. Его можно запустить как собеседника с автоответом:

```bash
pjsip-apps/bin/pjsua-x86_64-unknown-linux-gnu --null-audio --auto-answer=200 --local-port=5070 --no-tcp
```

В софтфоне заведите аккаунт с сервером `127.0.0.1`, портом `5070` и без регистрации, затем позвоните на любой номер.
