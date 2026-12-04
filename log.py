# $Id$
#
# pjsua Python GUI Demo
#
# Copyright (C)2013 Teluu Inc. (http://www.teluu.com)
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  USA 
#
import functools
import logging
import logging.handlers
import os
import sys
import time
import traceback
import tkinter as tk
from tkinter import ttk

import pjsua2 as pj

# При сборке без консоли (console=False) sys.stdout может быть None
write = getattr(sys.stdout, 'write', lambda s: None)

# Управляет выводом pjsua2-логов и отладочных print'ов в stdout.
# Если False — Logger и debug_print пишут только в окно логов/файл.
_log_to_console = True

# Лог приложения (ошибки, подавленные исключения). Файл подключается setup_file_logging();
# до этого записи никуда не пишутся.
logger = logging.getLogger('pypjphone')
logger.setLevel(logging.INFO)
logger.propagate = False
logger.addHandler(logging.NullHandler())

# Подавленное исключение в одном и том же месте пишется в лог не чаще раза за этот интервал
SWALLOW_LOG_INTERVAL = 60.0
_swallowed_seen = {}


def set_console_output(enabled):
    """Включить/выключить вывод в stdout для всех логов/отладочных сообщений."""
    global _log_to_console
    _log_to_console = bool(enabled)


def debug_print(*args, **kwargs):
    """Заменитель print(), уважающий настройку 'Log to console'. Без консоли (sys.stdout is None) не пишет."""
    if _log_to_console and sys.stdout is not None:
        print(*args, **kwargs)


def setup_file_logging(path, max_bytes=1000000, backups=3):
    """Писать лог приложения в файл path с ротацией (по умолчанию до 4 файлов по 1 МБ)."""
    for h in logger.handlers:
        if isinstance(h, logging.handlers.RotatingFileHandler):
            return
    try:
        handler = logging.handlers.RotatingFileHandler(path, maxBytes=max_bytes, backupCount=backups, encoding='utf-8')
    except OSError as e:
        debug_print('Cannot open log file %s: %s' % (path, e))
        return
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    logger.addHandler(handler)


def exception(msg):
    """Записать текущее исключение с трейсбеком. Вызывать внутри except."""
    logger.exception(msg)
    debug_print('%s\n%s' % (msg, traceback.format_exc()))


def swallowed():
    """Замена `pass` в `except Exception:` — исключение по-прежнему подавляется, но оставляет след в логе.

    Пишет тип, текст и место (файл:строка, функция). Одно и то же место — не чаще раза в
    SWALLOW_LOG_INTERVAL секунд, повторы считаются и выводятся счётчиком при следующей записи.
    """
    exc_type, exc, _tb = sys.exc_info()
    if exc_type is None:
        return
    frame = sys._getframe(1)
    key = (frame.f_code.co_filename, frame.f_lineno, exc_type)
    now = time.monotonic()
    seen = _swallowed_seen.get(key)
    if seen is not None and now - seen[0] < SWALLOW_LOG_INTERVAL:
        seen[1] += 1
        return
    repeats = seen[1] if seen is not None else 0
    _swallowed_seen[key] = [now, 0]
    msg = 'suppressed %s: %s at %s:%d in %s()' % (
        exc_type.__name__, exc, os.path.basename(frame.f_code.co_filename), frame.f_lineno, frame.f_code.co_name)
    if repeats:
        msg += ' (+%d repeats)' % repeats
    logger.info(msg)
    debug_print('[%s]' % msg)


def pj_callback(fn):
    """Декоратор для колбэков pjsua2 (onCallState и т.п.).

    Исключение, вылетевшее из Python-колбэка обратно в C++ pjsua2, может уронить процесс.
    Здесь оно записывается в лог с трейсбеком и не пробрасывается дальше.
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            exception('pjsua2 callback %s failed' % fn.__qualname__)
    return wrapper

class LogWindow(tk.Toplevel):
    """
    Log window
    """
    instance = None
    def __init__(self, app):
        tk.Toplevel.__init__(self, name='logwnd', width=640, height=480)
        LogWindow.instance = self
        self.app = app
        self.state('withdrawn')
        self.title('Log')
        self._createWidgets()
        self.protocol("WM_DELETE_WINDOW", self._onHide)

    def addLog(self, entry):
        """entry fields:
            int		level;
            string	msg;
            long	threadId;
            string	threadName;
        """
        self.addLog2(entry.level, entry.msg)

    def addLog2(self, level, msg):
        if level==5:
            tags = ('trace',)
        elif level==3:
            tags = ('info',)
        elif level==2:
            tags = ('warning',)
        elif level<=1:
            tags = ('error',)
        else:
            tags = None
        self.text.insert(tk.END, msg, tags)
        self.text.see(tk.END)

    def _createWidgets(self):
        self.rowconfigure(0, weight=1)
        self.rowconfigure(1, weight=0)
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=0)

        self.text = tk.Text(self, font=('Courier New', '8'), wrap=tk.NONE, undo=False, padx=4, pady=5)
        self.text.grid(row=0, column=0, sticky='nswe', padx=5, pady=5)

        scrl = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.text.yview)
        self.text.config(yscrollcommand=scrl.set)
        scrl.grid(row=0, column=1, sticky='nsw', padx=5, pady=5)

        scrl = ttk.Scrollbar(self, orient=tk.HORIZONTAL, command=self.text.xview)
        self.text.config(xscrollcommand=scrl.set)
        scrl.grid(row=1, column=0, sticky='we', padx=5, pady=5)

        self.text.bind("<Key>", self._onKey)

        self.text.tag_configure('normal', font=('Courier New', '8'), foreground='black')
        self.text.tag_configure('trace', font=('Courier New', '8'), foreground='#777777')
        self.text.tag_configure('info', font=('Courier New', '8', 'bold'), foreground='black')
        self.text.tag_configure('warning', font=('Courier New', '8', 'bold'), foreground='cyan')
        self.text.tag_configure('error', font=('Courier New', '8', 'bold'), foreground='red')

    def _onKey(self, event):
        # Ignore key event to make text widget read-only
        return "break"

    def _onHide(self):
        # Hide when close ('x') button is clicked
        self.withdraw()
        self.app.showLogWindow.set(0)


def writeLog2(level, msg):
    if LogWindow.instance:
        LogWindow.instance.addLog2(level, msg)

def writeLog(entry):
    if LogWindow.instance:
        LogWindow.instance.addLog(entry)

class Logger(pj.LogWriter):
    """
    Logger to receive log messages from pjsua2
    """
    def __init__(self):
        pj.LogWriter.__init__(self)

    def write(self, entry):
        try:
            # По желанию пользователя дублируем лог в stdout.
            if _log_to_console:
                write(entry.msg + "\r\n")
            writeLog(entry)
        except Exception:
            pass
