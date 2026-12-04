@echo off
chcp 65001 >nul
REM Запуск из каталога скрипта. Python должен совпадать по разрядности со сборкой _pjsua2.pyd (32-bit).
cd /d "%~dp0"

set PYTHONUNBUFFERED=1
if not defined PYEXE set PYEXE="C:\Program Files (x86)\Python314-32\python.exe"

%PYEXE% "%~dp0application.py"
