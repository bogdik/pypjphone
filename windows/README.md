# windows/overlay

Файлы, которые копируются **поверх** официального pjproject 2.14.1 (`C:\pjproject`) с заменой, чтобы собрать `_pjsua2.pyd` под Windows: `config_site.h`, решение VS2015, проект `swig_python_pjsua2`, скрипт `genSwigAndFix.bat`, проекты Opus и bcg729, заголовки кодеков.

Сторонние библиотеки (Opus, bcg729, SDL2, OpenH264, libvpx) сюда не входят, их нужно скачать отдельно.

Полная инструкция: [docs/BUILD_WINDOWS.md](../docs/BUILD_WINDOWS.md).
