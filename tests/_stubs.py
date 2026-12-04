# -*- coding: utf-8 -*-
"""Заглушка pjsua2 для тестов: модули приложения импортируются без собранной библиотеки."""
import os
import sys
import types
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


class _PjBase:
    def __init__(self, *args, **kwargs):
        pass

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        value = mock.MagicMock(name=name)
        object.__setattr__(self, name, value)
        return value


def _module_getattr(name):
    if name.startswith('__'):
        raise AttributeError(name)
    if name[:1].isupper() and not name.isupper() and not name.startswith('PJ'):
        cls = type(name, (_PjBase,), {})
        setattr(stub, name, cls)
        return cls
    return 0


stub = types.ModuleType('pjsua2')
stub.__getattr__ = _module_getattr
sys.modules['pjsua2'] = stub
