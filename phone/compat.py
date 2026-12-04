# -*- coding: utf-8 -*-
"""Опциональные зависимости. Если модуль недоступен, соответствующее имя равно None."""

try:
    import pystray
    from pystray import MenuItem as item
except Exception:  # pystray может падать не только с ImportError (нет backend'а трея)
    pystray = None
    item = None

try:
    import dtmf_inband
except ImportError:
    dtmf_inband = None

try:
    import rest_api
except ImportError:
    rest_api = None
