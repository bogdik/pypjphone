1. Скачиваем проект pjproject
2. Распаковываем его в папку C:\pjproject
3. Скачиваем и устанавливаем Visual Studio 2015 (можно community edition)
4. Скачиваем и утсановливаем CMake для x32 ставим строго в C:\Cmake с добавлением в PATH (https://github.com/Kitware/CMake/releases/download/v4.3.0-rc2/cmake-4.3.0-rc2-windows-i386.msi)
5. Скачиваем и устанавливаем OpenSSL-Win32 (https://slproweb.com/download/Win32OpenSSL-3_6_1.exe) ставим в C:\ по итогу у вас должна появится папка C:\OpenSSL-Win32
6. Скачиваем YASM (https://github.com/yasm/yasm/releases/download/v1.3.0/yasm-1.3.0-win32.exe) переименовываем в yasm.exe и можно положить в папку C:\CMake\bin
6. Скачиваем и устанавливаем Python для x32 в C:\Python с добовление в PATH (По итогу у вас должен быть рабочий C:\Python\python.exe )
7. Скачать SWIG (https://sourceforge.net/projects/swig/files/swigwin/swigwin-4.4.1/swigwin-4.4.1.zip/download) распаковать swig.exe и папку Lib в C:\CMake\bin
7. Из папки с проектом копируем pjproject в C:\ с заменой
8. Запустить C:\pjproject\pjsip-apps\src\swig\genSwig.bat
8. Открываем прокет в Visual Studio 2015 файл pjproject-vs14.sln выставляем сверху режим Release (если стоит Debug) и платформу Win32
9. Далее выделяем всё от libacesclasses до swig_python_pjsua2 с зажатим shift далее правой клавижей мыши и Properties в General -> Platform Toolset выбираете Visual Studio 2015 и применить
10. Справа в списке правой клавишей на swig_python_pjsua2 и нажимаем Build
11. После успешной компиляции файл C:\pjproject\pjsip-apps\lib\swig_python_pjsua2-i386-Win32-vc14-Release.pyd переносим в папку с Программой и переименовываем в _pjsua2.pyd
12. Файл C:\pjproject\pjsip-apps\src\swig\pjsua2.py переносим в папку с Программой