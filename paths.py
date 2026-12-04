# -*- coding: utf-8 -*-
"""Central paths for DB and config files. JSON DB files live in db/; config.conf stays in project root.
When running as PyInstaller exe (frozen): config/db next to exe; img/ from bundle (sys._MEIPASS)."""
import os
import sys

if getattr(sys, 'frozen', False):
	_BASE = os.path.dirname(sys.executable)
	_RESOURCE_BASE = getattr(sys, '_MEIPASS', _BASE)
else:
	_BASE = os.path.dirname(os.path.abspath(__file__))
	_RESOURCE_BASE = _BASE

DB_DIR = os.path.join(_BASE, 'db')
IMG_DIR = os.path.join(_RESOURCE_BASE, 'img')

CALLS_DB_PATH = os.path.join(DB_DIR, 'calls.json')
CONTACTS_DB_PATH = os.path.join(DB_DIR, 'contacts.json')
CONFIG_FILE = os.path.join(_BASE, 'config.conf')
APP_LOG_FILE = os.path.join(_BASE, 'pypjphone.log')  # ошибки и подавленные исключения приложения
WINDOW_OPTIONS_FILE = os.path.join(DB_DIR, 'window_options.json')
VIDEO_OPTIONS_FILE = os.path.join(DB_DIR, 'video_options.json')
API_CONFIG_FILE = os.path.join(DB_DIR, 'api_config.json')
CHAT_HISTORY_FILE = os.path.join(DB_DIR, 'chats.json')


def ensure_db_dir():
	"""Create db directory if it does not exist."""
	os.makedirs(DB_DIR, exist_ok=True)


def img_path(name):
	"""Path to file in img/ (works when running from source or from PyInstaller bundle)."""
	return os.path.join(IMG_DIR, name)
