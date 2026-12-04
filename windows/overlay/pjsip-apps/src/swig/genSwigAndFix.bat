@echo off
REM Copy OpenSSL include (openssl folder) to pjlib\include
if exist "C:\OpenSSL-Win32\include\openssl" (
  xcopy "C:\OpenSSL-Win32\include\openssl" "C:\pjproject\pjlib\include\openssl\" /E /I /Y >nul
  echo OpenSSL include copied to pjlib\include
)

REM Copy SDL2 include contents to pjmedia\include
if exist "C:\pjproject\third_party\SDL2\include" (
  xcopy "C:\pjproject\third_party\SDL2\include\*" "C:\pjproject\pjmedia\include\" /E /Y /I >nul
  echo SDL2 include copied to pjmedia\include
)

REM Copy FFMPEG include contents to pjlib\include
if exist "C:\pjproject\third_party\ffmpeg\include" (
  xcopy "C:\pjproject\third_party\ffmpeg\include\*" "C:\pjproject\pjlib\include\" /E /Y /I >nul
  echo FFMPEG include copied to pjmedia\include
)

swig -c++ -python ^
  -o pjsua2_wrap.cxx ^
  -oh pjsua2_wrap.h ^
  -I..\..\..\pjlib\include ^
  -I..\..\..\pjlib-util\include ^
  -I..\..\..\pjnath\include ^
  -I..\..\..\pjmedia\include ^
  -I..\..\..\pjsip\include ^
  pjsua2.i

copy pjsua2_wrap.cxx ..\
copy pjsua2_wrap.h ..\

set FILE=C:\pjproject\pjmedia\src\pjmedia-codec\opus.c

powershell -NoProfile -ExecutionPolicy Bypass -Command "$f='C:\pjproject\pjmedia\src\pjmedia-codec\opus.c'; $t=Get-Content $f -Raw; $t=$t -replace 'libopus\.a','libopuscodec--Win32-vc-Release.lib'; Set-Content $f $t"
echo Done

set "VCXPROJ=C:\pjproject\pjmedia\build\pjmedia_codec.vcxproj"

echo Patching %VCXPROJ% to add BCG729_STATIC...

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$f='%VCXPROJ%';" ^
  "$t = Get-Content $f -Raw;" ^
  "$old = '<PreprocessorDefinitions>_LIB;%%(PreprocessorDefinitions)</PreprocessorDefinitions>'; " ^
  "$new = '<PreprocessorDefinitions>_LIB;BCG729_STATIC;%%(PreprocessorDefinitions)</PreprocessorDefinitions>'; " ^
  "if ($t -like '*BCG729_STATIC*') { Write-Host 'BCG729_STATIC already present, nothing to do.' } else { " ^
  "  $t = $t -replace [regex]::Escape($old), $new; " ^
  "  Set-Content $f $t; " ^
  "  Write-Host 'BCG729_STATIC added.' " ^
  "}"