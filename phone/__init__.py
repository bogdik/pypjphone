# -*- coding: utf-8 -*-
"""Части главного окна PhoneMain, вынесенные из application.py.

Каждый модуль содержит миксин с группой методов PhoneMain; сам класс
собирается в application.py:

    class PhoneMain(VideoMixin, CallsMixin, ..., tk.Tk)

Миксины не имеют собственного состояния и __init__ — все атрибуты
создаются в PhoneMain.__init__.
"""
