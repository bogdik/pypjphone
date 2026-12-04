# -*- mode: python ; coding: utf-8 -*-
# Сборка exe: pyinstaller build_exe.spec
# Требуется: pip install pyinstaller; pjsua2 и остальные зависимости установлены в окружении.

import os
import sys

# Исключаем pythonVV.dll и _pjsua2.pyd из UPX, чтобы не ломать загрузчик и нативные модули
_upx_exclude = ['python%d%d.dll' % (sys.version_info.major, sys.version_info.minor), '_pjsua2.pyd']

# Каталог проекта (где лежит application.py и img/)
PROJECT_DIR = os.path.dirname(os.path.abspath(SPEC))

# Данные: иконки и картинки из img/ (попадут в bundle, пути через paths.img_path())
img_dir = os.path.join(PROJECT_DIR, 'img')
if os.path.isdir(img_dir):
    datas_img = [(img_dir, 'img')]  # (src, dest in bundle) — каталог img/ в корень bundle
else:
    datas_img = []

# Локальные модули приложения
hidden_imports = [
    'account', 'accountconfig', 'accountsetting', 'buddy', 'buddyconfig',
    'call', 'chat', 'chatgui', 'endpoint', 'log', 'paths', 'settings',
    'api_config', 'dtmf_inband', 'rest_api', 'version',
    'phone', 'phone.accounts', 'phone.api_accounts', 'phone.api_calls', 'phone.api_data',
    'phone.calls', 'phone.compat', 'phone.contacts', 'phone.controls', 'phone.dialogs',
    'phone.history', 'phone.utils', 'phone.video',
    # Явно подтягиваем зависимости, которые могут не попасть при анализе
    'pjsua2', '_pjsua2',
    'PIL', 'PIL.Image', 'PIL.ImageTk', 'PIL._tkinter_finder',
    'pystray', 'pystray._win32',
    'tinydb', 'tinydb.database', 'tinydb.storages', 'tinydb.storages.JSONStorage',
]

# pjsua2 — подтягиваем все DLL из каталога, где лежит _pjsua2.pyd (без импорта pjsua2).
datas_pj = []
binaries_pj = []
for _path in [PROJECT_DIR] + __import__('sys').path:
    _pyd = os.path.join(os.path.abspath(_path), '_pjsua2.pyd')
    if os.path.isfile(_pyd):
        _dir = os.path.dirname(_pyd)
        for _f in os.listdir(_dir):
            if _f.lower().endswith(('.dll', '.pyd')):
                binaries_pj.append((os.path.join(_dir, _f), '.'))
        break

a = Analysis(
    [os.path.join(PROJECT_DIR, 'application.py')],
    pathex=[PROJECT_DIR],
    datas=datas_img + datas_pj,
    binaries=binaries_pj,
    hiddenimports=hidden_imports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        'matplotlib', 'numpy', 'pandas', 'scipy', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6',
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='PyPjPhone',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=_upx_exclude,
    runtime_tmpdir=None,
    console=False,   # False = без консоли (GUI). Для отладки поставьте True.
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(img_dir, 'pypjphone.ico') if os.path.isfile(os.path.join(img_dir, 'pypjphone.ico')) else None,
)
