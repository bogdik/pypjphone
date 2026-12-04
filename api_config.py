# -*- coding: utf-8 -*-
"""REST API configuration: passive (listen) and active (poll) modes."""
import os
import json

from paths import API_CONFIG_FILE
import log

DEFAULT_PORT = 8765
DEFAULT_ACTIVE_INTERVAL = 30


class ApiConfig:
    def __init__(self):
        self.passive_enabled = False
        self.passive_port = DEFAULT_PORT
        self.passive_host = '127.0.0.1'  # bind to localhost by default
        self.active_enabled = False
        self.active_url = ''
        self.active_interval_sec = DEFAULT_ACTIVE_INTERVAL
        self.active_ssl_verify = True   # False — для самоподписанных сертификатов (только для доверенных серверов)
        self.token = ''  # optional auth: X-API-Token or ?token=...

    def load(self, path=None):
        path = path or API_CONFIG_FILE
        if not os.path.exists(path):
            return
        try:
            with open(path, 'r', encoding='utf-8') as f:
                d = json.load(f)
            self.passive_enabled = d.get('passive_enabled', self.passive_enabled)
            self.passive_port = int(d.get('passive_port', self.passive_port))
            self.passive_host = d.get('passive_host', self.passive_host)
            self.active_enabled = d.get('active_enabled', self.active_enabled)
            self.active_url = d.get('active_url', self.active_url)
            self.active_interval_sec = int(d.get('active_interval_sec', self.active_interval_sec))
            self.active_ssl_verify = d.get('active_ssl_verify', self.active_ssl_verify)
            self.token = d.get('token', self.token)
        except Exception:
            log.swallowed()

    def save(self, path=None):
        path = path or API_CONFIG_FILE
        try:
            d = {
                'passive_enabled': self.passive_enabled,
                'passive_port': self.passive_port,
                'passive_host': self.passive_host,
                'active_enabled': self.active_enabled,
                'active_url': self.active_url,
                'active_interval_sec': self.active_interval_sec,
                'active_ssl_verify': self.active_ssl_verify,
                'token': self.token,
            }
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(d, f, indent=2)
        except Exception:
            log.swallowed()
