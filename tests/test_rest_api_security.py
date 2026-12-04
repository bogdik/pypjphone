# -*- coding: utf-8 -*-
"""Защита passive REST API: токен, Content-Type, Host, CORS. Поднимается настоящий HTTP-сервер."""
import http.client
import json
import queue
import threading
import unittest
from http.server import HTTPServer
from unittest import mock

import _stubs  # noqa: F401  (подменяет pjsua2)
import log
import rest_api
from api_config import ApiConfig

TOKEN = 'test-token-123'


class FakeApp:
    """Минимальное приложение: команды API выполняются потоком-«главным циклом»."""

    def __init__(self):
        self._api_queue = queue.Queue()
        self.accList = []
        self.calls = []
        self._stop = threading.Event()
        self._worker = threading.Thread(target=self._loop, daemon=True)
        self._worker.start()

    def _loop(self):
        while not self._stop.is_set():
            try:
                fn, args, event, holder = self._api_queue.get(timeout=0.05)
            except queue.Empty:
                continue
            try:
                holder['result'] = fn(*args)
            except Exception as e:
                holder['error'] = str(e)
            event.set()

    def stop(self):
        self._stop.set()

    def apiGetStatus(self):
        return {'status': 'ok'}

    def apiMakeCall(self, account, number):
        self.calls.append(number)
        return True


class RestApiSecurityTest(unittest.TestCase):
    def setUp(self):
        self.cfg = ApiConfig()
        self.cfg.passive_enabled = True
        self.cfg.passive_host = '127.0.0.1'
        self.cfg.token = TOKEN
        self.app = FakeApp()
        self.addCleanup(self.app.stop)
        for p in (mock.patch.object(rest_api, '_app', self.app),
                  mock.patch.object(rest_api, '_api_config', self.cfg),
                  mock.patch.object(log, 'debug_print')):
            p.start()
            self.addCleanup(p.stop)
        rest_api.ApiHandler.log_message = lambda *a, **k: None
        self.server = HTTPServer(('127.0.0.1', 0), rest_api.ApiHandler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, headers=None, host=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        hdrs = dict(headers or {})
        if host is not None:
            conn.putrequest(method, path, skip_host=True)
            conn.putheader('Host', host)
        else:
            conn.putrequest(method, path)
        data = body.encode('utf-8') if isinstance(body, str) else body
        if data is not None:
            hdrs.setdefault('Content-Length', str(len(data)))
        for k, v in hdrs.items():
            conn.putheader(k, v)
        conn.endheaders(data)
        resp = conn.getresponse()
        payload = resp.read()
        conn.close()
        return resp, payload

    # --- токен ---
    def test_get_without_token_rejected(self):
        resp, _ = self.request('GET', '/api/status')
        self.assertEqual(resp.status, 401)

    def test_get_with_wrong_token_rejected(self):
        resp, _ = self.request('GET', '/api/status', headers={'X-API-Token': 'nope'})
        self.assertEqual(resp.status, 401)

    def test_token_via_header_bearer_and_query(self):
        for headers, path in (({'X-API-Token': TOKEN}, '/api/status'),
                              ({'Authorization': 'Bearer ' + TOKEN}, '/api/status'),
                              ({}, '/api/status?token=' + TOKEN)):
            resp, body = self.request('GET', path, headers=headers)
            self.assertEqual(resp.status, 200, (headers, path))
            self.assertEqual(json.loads(body), {'status': 'ok'})

    def test_empty_configured_token_rejects_everything(self):
        self.cfg.token = ''
        resp, _ = self.request('GET', '/api/status', headers={'X-API-Token': ''})
        self.assertEqual(resp.status, 401)

    # --- Content-Type: простой кросс-доменный POST из браузера (text/plain) не выполняется ---
    def test_post_text_plain_rejected_and_call_not_made(self):
        resp, _ = self.request('POST', '/api/call', body='{"number": "900"}',
                               headers={'X-API-Token': TOKEN, 'Content-Type': 'text/plain'})
        self.assertEqual(resp.status, 415)
        self.assertEqual(self.app.calls, [])

    def test_post_json_accepted(self):
        resp, body = self.request('POST', '/api/call', body='{"number": "101"}',
                                  headers={'X-API-Token': TOKEN, 'Content-Type': 'application/json; charset=utf-8'})
        self.assertEqual(resp.status, 200)
        self.assertEqual(json.loads(body), {'ok': True})
        self.assertEqual(self.app.calls, ['101'])

    def test_post_without_token_rejected(self):
        resp, _ = self.request('POST', '/api/call', body='{"number": "900"}',
                               headers={'Content-Type': 'application/json'})
        self.assertEqual(resp.status, 401)
        self.assertEqual(self.app.calls, [])

    # --- Host (DNS rebinding) ---
    def test_foreign_host_header_rejected_on_loopback(self):
        resp, _ = self.request('GET', '/api/status', headers={'X-API-Token': TOKEN}, host='evil.example:%d' % self.port)
        self.assertEqual(resp.status, 403)

    def test_loopback_host_names_allowed(self):
        for host in ('127.0.0.1:%d' % self.port, 'localhost:%d' % self.port, '[::1]:%d' % self.port, 'localhost'):
            resp, _ = self.request('GET', '/api/status', headers={'X-API-Token': TOKEN}, host=host)
            self.assertEqual(resp.status, 200, host)

    def test_host_not_checked_when_listening_on_other_interface(self):
        self.cfg.passive_host = '0.0.0.0'
        resp, _ = self.request('GET', '/api/status', headers={'X-API-Token': TOKEN}, host='phone.lan:%d' % self.port)
        self.assertEqual(resp.status, 200)

    # --- CORS ---
    def test_cors_disabled_by_default(self):
        self.assertFalse(ApiConfig().cors_allow_any)
        resp, _ = self.request('GET', '/api/status', headers={'X-API-Token': TOKEN, 'Origin': 'https://evil.example'})
        self.assertIsNone(resp.getheader('Access-Control-Allow-Origin'))
        resp, _ = self.request('OPTIONS', '/api/call', headers={'Origin': 'https://evil.example'})
        self.assertEqual(resp.status, 403)
        self.assertIsNone(resp.getheader('Access-Control-Allow-Origin'))

    def test_cors_enabled_explicitly(self):
        self.cfg.cors_allow_any = True
        resp, _ = self.request('GET', '/api/status', headers={'X-API-Token': TOKEN})
        self.assertEqual(resp.getheader('Access-Control-Allow-Origin'), '*')
        resp, _ = self.request('OPTIONS', '/api/call')
        self.assertEqual(resp.status, 204)
        self.assertEqual(resp.getheader('Access-Control-Allow-Origin'), '*')


class ApiConfigTokenTest(unittest.TestCase):
    def test_ensure_token_generates_once(self):
        cfg = ApiConfig()
        self.assertTrue(cfg.ensure_token())
        token = cfg.token
        self.assertGreaterEqual(len(token), 24)
        self.assertFalse(cfg.ensure_token())
        self.assertEqual(cfg.token, token)

    def test_save_load_roundtrip(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'api.json')
            cfg = ApiConfig()
            cfg.token, cfg.cors_allow_any, cfg.passive_port = 'abc', True, 9000
            cfg.save(path)
            loaded = ApiConfig()
            loaded.load(path)
            self.assertEqual((loaded.token, loaded.cors_allow_any, loaded.passive_port), ('abc', True, 9000))


if __name__ == '__main__':
    unittest.main()
