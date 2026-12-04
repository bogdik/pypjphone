@echo off
REM Сборка exe тем же Python, под которым ставили pjsua2 (32-bit).
set PYEXE="C:\Program Files (x86)\Python314-32\python.exe"

%PYEXE% -m PyInstaller build_exe.spec
echo.
pause
