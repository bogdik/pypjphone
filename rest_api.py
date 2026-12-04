# -*- coding: utf-8 -*-
"""
REST API for softphone control.
- Passive mode: HTTP server listens on a port, receives commands (GET/POST).
- Active mode (TR-069 style): softphone periodically requests a URL and executes returned commands.

Passive API endpoints:
  GET  /api/status   - full status (accounts with dnd/auto_answer/registration, calls, incoming, dial_state, selected_account, mute)
  GET  /api/accounts - list accounts
  GET  /api/calls    - list active calls and incoming
  GET  /api/dnd?account=name      - get DND state
  GET  /api/autoanswer?account=name - get auto-answer state
  GET  /api/mute         - get microphone (mic) mute state (muted, mute_mic)
  GET  /api/mute_speaker - get speakers mute state (muted, mute_speaker)
  GET  /api/record_status - get recording status (recording: bool, file?: str)
  GET  /api/history?limit=50     - call history (id, type, number, calltime, reason)
  DELETE /api/history?id=<id>   - удалить одну запись истории по id
  DELETE /api/history            - удалить все записи истории
  POST /api/redial - body: {"account": "name"} (опционально) - повторный звонок последнему номеру
  GET  /api/volume - получить уровни громкости (playback, capture: 0-100)
  POST /api/volume - body: {"playback": 0-100, "capture": 0-100} - установить уровни громкости
  GET  /api/video - получить статус видео (enabled: bool)
  POST /api/video - body: {"enabled": true/false} - включить/выключить видео
  GET  /api/call/info?account=name&call_id=id - получить детальную информацию о звонке
  POST /api/contacts/import - body: multipart/form-data с файлом CSV - импорт контактов
  GET  /api/contacts/export - скачать CSV файл с контактами
  POST /api/chat/send - body: {"account": "name", "number": "123", "message": "text"} - отправить SIP MESSAGE
  GET  /api/chat/history?account=name&number=123&limit=50 - получить историю чата
  POST /api/call     - body: {"account": "name", "number": "123"}
  POST /api/hangup   - hangup current call
  POST /api/answer   - answer incoming call
  POST /api/reject   - reject (decline) first incoming call
  POST /api/mute     - microphone (mic): toggle or body {"muted": true/false}
  POST /api/mute_speaker - speakers: body {"muted": true/false}
  POST /api/record   - toggle recording
  POST /api/hold     - body: {"hold": true/false} - hold/unhold current call
  POST /api/dtmf     - body: {"digits": "123#"} - send DTMF to current call
  POST /api/transfer - body: {"number": "123"} - blind transfer current call
  POST /api/dnd      - body: {"account": "name", "enabled": true}
  POST /api/autoanswer - body: {"account": "name", "enabled": true}
  POST /api/account/select - body: {"account": "name"}
  POST /api/account/register - body: {"account": "name"} — включить регистрацию (Reregister)
  POST /api/account/unregister - body: {"account": "name"} — отключить регистрацию (Unregister)
  POST /api/account/status - body: {"account": "name", "status": "online"|"invisible"|"away"|"busy"} — статус присутствия
  POST /api/account/remove - body: {"account": "name"}
  POST /api/account/add - body: JSON с параметрами Account Settings:
    Обязательные: name, reg_server (или regServer)
    Опциональные: reg_port/regPort (5060), proxy_server/proxyServer, transport,
                  login (SIP identity, user part для idUri; если не задан — используется username),
                  username/auth_username, password/auth_password,
                  pickup_pref/pickupPref, ringtone, recording_path/recordingPath,
                  auto_record/autoRecord (bool), dnd (bool), auto_answer/autoAnswer (bool),
                  auto_transfer/autoTransfer, priority, id_uri/idUri
  POST /api/account/edit - body: JSON с параметрами Account Settings:
    Обязательные: account (или name) - имя редактируемого аккаунта
    Опциональные: все параметры Account Settings (см. account/add выше)
                  Если параметр не указан, сохраняется старое значение

  Fast dial (CRUD):
  GET  /api/fastdial?account=name - список быстрых номеров аккаунта (id, name, number, type, uri)
  POST /api/fastdial - добавить: body {"account": "name", "name": "...", "number": "...", "type": "Speed Dial"|"Transfer"|"BLF"}
  POST /api/fastdial/edit - изменить: body {"account": "name", "id": <id>, "name"?, "number"?, "type"?}
  POST /api/fastdial/remove - удалить: body {"account": "name", "id": <id>}

  Contacts (CRUD):
  GET  /api/contacts - список контактов (id, name, number)
  POST /api/contacts - добавить: body {"name": "...", "number": "..."}
  POST /api/contacts/edit - изменить: body {"id": <id>, "name"?, "number"?}
  POST /api/contacts/remove - удалить: body {"id": <id>}

Auth (required): every request must carry the token from Settings -> REST API:
  header X-API-Token: <token>, header Authorization: Bearer <token>, or query ?token=<token>.
  If the token is empty when the passive API starts, a random one is generated and saved.
Requests: POST bodies must be sent with Content-Type: application/json (otherwise 415).
  When listening on 127.0.0.1/localhost, the Host header must be a loopback name (DNS rebinding protection).
CORS: Access-Control-Allow-Origin: * is sent only if "cors_allow_any" is enabled in settings.

Active mode: server returns JSON with "commands": [{"action": "call", "account": "", "number": "123"}, ...]
  Actions: call, hangup, answer, reject, mute, record, hold, conference, dtmf, transfer, dnd, autoanswer, account_select, account_register, account_unregister, account_status, account_remove, account_add, account_edit, fastdial_list, fastdial_add, fastdial_edit, fastdial_remove, contacts_list, contact_add, contact_edit, contact_remove, call_history/history, history_remove, history_clear, record_status, redial, volume_get, volume_set, video_get, video_set, call_info, contacts_import, contacts_export, chat_send, chat_history.
  reject: {"action": "reject"}
  hold: {"action": "hold", "hold": true/false}
  conference: {"action": "conference", "account": "name"} (account опционален, по умолчанию текущий активный аккаунт)
  get_accounts: {"action": "get_accounts"} -> softphone пришлёт событие 'accounts' с данными apiGetStatus()['accounts']
  call: {"action": "call", "account": "name", "number": "123"} (account опционален, если не указан - используется выбранный/первый аккаунт)
  mute: {"action": "mute", "muted": true/false} (mic)
  mute_speaker: {"action": "mute_speaker", "muted": true/false} (speakers)
  dtmf: {"action": "dtmf", "digits": "123"}
  transfer: {"action": "transfer", "number": "123"}
  dnd: {"action": "dnd", "account": "name", "enabled": true}
  autoanswer: {"action": "autoanswer", "account": "name", "enabled": true}
  account_add: {"action": "account_add", "name": "...", "reg_server": "...", "username": "...", "password": "...", ...}
    Поддерживает все параметры Account Settings (см. POST /api/account/add выше)
  account_edit: {"action": "account_edit", "account": "name", "reg_server": "...", ...}
    Поддерживает все параметры Account Settings (см. POST /api/account/edit выше)
  account_register: {"action": "account_register", "account": "name"}
  account_unregister: {"action": "account_unregister", "account": "name"}
  account_status / presence: {"action": "account_status", "account": "name", "status": "online"|"invisible"|"away"|"busy"}
  fastdial_list: {"action": "fastdial_list", "account": "name"} -> softphone пришлёт событие fastdial_list с {account, fastdial: [{id, name, number, type, uri}, ...]}
  fastdial_add: {"action": "fastdial_add", "account": "name", "name": "...", "number": "...", "type": "Speed Dial"|"Transfer"|"BLF"}
  fastdial_edit: {"action": "fastdial_edit", "account": "name", "id": <id>, "name"?, "number"?, "type"?}
  fastdial_remove: {"action": "fastdial_remove", "account": "name", "id": <id>}
  contacts_list: {"action": "contacts_list"} -> softphone пришлёт событие contacts_list с {contacts: [{id, name, number}, ...]}
  contact_add: {"action": "contact_add", "name": "...", "number": "..."}
  contact_edit: {"action": "contact_edit", "id": <id>, "name"?, "number"?}
  contact_remove: {"action": "contact_remove", "id": <id>}
  call_history / history: {"action": "call_history", "limit": 50} -> softphone пришлёт событие call_history с {history: [{id, type, number, calltime, reason}, ...], limit: <limit>}
  history_remove: {"action": "history_remove", "id": <id>} - удалить одну запись истории
  history_clear: {"action": "history_clear"} - удалить все записи истории
  record_status: {"action": "record_status"} -> softphone пришлёт событие record_status с {recording: bool, file?: str}
  redial: {"action": "redial", "account": "name"} (account опционален) - повторный звонок последнему номеру
  volume_get: {"action": "volume_get"} -> softphone пришлёт событие volume_status с {playback: 0-100, capture: 0-100}
  volume_set: {"action": "volume_set", "playback": 0-100, "capture": 0-100} - установить уровни громкости
  video_get: {"action": "video_get"} -> softphone пришлёт событие video_status с {enabled: bool}
  video_set: {"action": "video_set", "enabled": true/false} - включить/выключить видео
  call_info: {"action": "call_info", "account": "name", "call_id": <id>} (опционально) -> softphone пришлёт событие call_info с деталями звонка
  contacts_import: {"action": "contacts_import", "file_path": "/path/to/file.csv"} - импорт контактов из CSV
  contacts_export: {"action": "contacts_export", "file_path": "/path/to/file.csv"} - экспорт контактов в CSV
  chat_send: {"action": "chat_send", "account": "name", "number": "123", "message": "text"} - отправить SIP MESSAGE
  chat_history: {"action": "chat_history", "account": "name", "number": "123", "limit": 50} -> softphone пришлёт событие chat_history с {account, number, history: [...], limit}

Events (POST to active_url when TR-069/active mode is enabled):
  incoming_call   - incoming ring (account, number)
  incoming_rejected - rejected (e.g. dnd) (account, number, reason)
  call_answered  - incoming answered (account, number)
  incoming_ignored - user closed incoming popup without answer/decline; ringtone stopped, call still in list (account, number)
  incoming_missed - incoming not answered (number)
  outgoing_call  - outgoing started (account, number[, dtmf_after_connect: [{pause_ms, digits}, ...]])
  dtmf_sent      - DTMF отправлен во время разговора (account, digits)
  call_ended     - call disconnected (account, number, direction, reason, duration)
  recording_started - manual record on (number)
  recording_stopped - manual record off (number, file)
  account_add_ok / account_add_fail - после добавления аккаунта (account[, error])
  account_edit_ok / account_edit_fail - после редактирования аккаунта (account[, error])
  account_registered / account_register_fail - после register (account[, error])
  account_unregistered / account_unregister_fail - после unregister (account[, error])
  dnd_changed - при смене DND в UI или через API (account, enabled)
  autoanswer_changed - при смене автоответа в UI или через API (account, enabled)
  presence_changed - при смене статуса в UI: Online/Invisible/Away/Busy (account, status)
  All include "event" and "timestamp" (ISO).

Account add/edit дополнительно поддерживают (SIP Features, Media, NAT):
  SIP: prack_use (100rel), timer_use (session_timer), timer_expires, publish_enabled (presence), mwi_enabled
  NAT (SIP): contact_rewrite, via_rewrite, sdp_rewrite, sip_outbound, udp_ka_interval
  Media/SRTP: srtp_use ("disable"|"mandatory"|"optional"), srtp_secure_signaling (0|1|2 или "none"|"tls"|"sips"),
    media_port, media_port_range, lock_codec, ipv6_use
  NAT: sip_stun_use, media_stun_use ("default"|"disable"), ice_enabled, ice_aggressive, ice_always_update, ice_no_host_cands,
    turn_enabled, turn_server, turn_conn_type ("udp"|"tcp"), turn_username, turn_password
"""
import hmac
import json
import threading
import time
import ssl
from datetime import datetime
import urllib.request
import urllib.error
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler
import log

# Will be set when API is started
_app = None
_api_config = None


def send_event(app, event_type, **payload):
    """Send event to TR-069 server (active_url) if active mode is enabled. Non-blocking."""
    api_config = getattr(app, 'api_config', None)
    if not api_config or not api_config.active_enabled or not (api_config.active_url or '').strip():
        return
    url = api_config.active_url.strip()
    payload['event'] = event_type
    payload['timestamp'] = datetime.now().isoformat()

    def _post():
        try:
            data = json.dumps(payload).encode('utf-8')
            req = urllib.request.Request(url, data=data, method='POST')
            req.add_header('Content-Type', 'application/json; charset=utf-8')
            if api_config.token:
                req.add_header('X-API-Token', api_config.token)
            ctx = None
            if url.lower().startswith('https') and not getattr(api_config, 'active_ssl_verify', True):
                ctx = ssl._create_unverified_context()
            urllib.request.urlopen(req, timeout=10, context=ctx)
        except Exception:
            log.swallowed()

    t = threading.Thread(target=_post, daemon=True)
    t.start()


LOOPBACK_HOSTS = ('127.0.0.1', 'localhost', '::1')


def _check_token(handler):
    """Токен обязателен: без настроенного токена запросы не принимаются."""
    expected = (_api_config.token or '') if _api_config else ''
    if not expected:
        return False
    token = handler.headers.get('X-API-Token') or ''
    if not token:
        auth = handler.headers.get('Authorization') or ''
        if auth.lower().startswith('bearer '):
            token = auth[7:].strip()
    if not token:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(handler.path).query)
        token = (qs.get('token') or [''])[0]
    return hmac.compare_digest(token.encode('utf-8'), expected.encode('utf-8'))


def _host_header_name(value):
    """Имя хоста из заголовка Host без порта: '127.0.0.1:8765' -> '127.0.0.1', '[::1]:8765' -> '::1'."""
    value = (value or '').strip().lower()
    if value.startswith('['):
        return value[1:value.find(']')] if ']' in value else value[1:]
    return value.rsplit(':', 1)[0] if value.count(':') == 1 else value


def _check_host(handler):
    """Защита от DNS rebinding: при прослушивании loopback принимаем только loopback-имена в Host."""
    bind = ((_api_config.passive_host if _api_config else '') or '127.0.0.1').strip().lower()
    if bind not in LOOPBACK_HOSTS:
        return True
    return _host_header_name(handler.headers.get('Host')) in LOOPBACK_HOSTS


def _is_json_request(handler):
    ctype = (handler.headers.get('Content-Type') or '').split(';', 1)[0].strip().lower()
    return ctype == 'application/json'


def _cors_enabled():
    return bool(_api_config and getattr(_api_config, 'cors_allow_any', False))


def _run_on_main(fn, *args):
    """Run fn(*args) on main thread; return result or raise."""
    event = threading.Event()
    result_holder = {}
    _app._api_queue.put((fn, args, event, result_holder))
    if not event.wait(timeout=10):
        raise TimeoutError('API command timeout')
    if 'error' in result_holder:
        raise RuntimeError(result_holder['error'])
    return result_holder.get('result')


class ApiHandler(BaseHTTPRequestHandler):
    def _send_json(self, status, data):
        body = json.dumps(data).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        if _cors_enabled():
            self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Content-Length', len(body))
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, status, message):
        self._send_json(status, {'error': message})

    def _reject_request(self, post=False):
        """Общие проверки запроса. Возвращает True, если ответ с ошибкой уже отправлен."""
        if not _check_host(self):
            self._send_error_json(403, 'Host not allowed')
            return True
        if not _check_token(self):
            self._send_error_json(401, 'Invalid or missing token')
            return True
        if post and not _is_json_request(self):
            self._send_error_json(415, 'Content-Type must be application/json')
            return True
        return False

    def do_OPTIONS(self):
        # Preflight браузера: без включённого CORS отвечаем без разрешающих заголовков — браузер запрос не отправит
        if not _cors_enabled():
            self.send_response(403)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-API-Token, Authorization')
        self.end_headers()

    def do_GET(self):
        if self._reject_request():
            return
        path = urllib.parse.urlparse(self.path).path
        if path == '/api/status' or path == '/api/':
            try:
                data = _run_on_main(_app.apiGetStatus)
                self._send_json(200, data)
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/accounts':
            try:
                data = _run_on_main(_app.apiGetStatus)
                self._send_json(200, {'accounts': data.get('accounts', [])})
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/calls':
            try:
                data = _run_on_main(_app.apiGetStatus)
                self._send_json(200, {'calls': data.get('calls', []), 'incoming': data.get('incoming', [])})
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/dnd':
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            account_name = (qs.get('account') or [''])[0]
            try:
                val = _run_on_main(_app.apiGetDnd, account_name)
                self._send_json(200, {'dnd': val, 'account': account_name})
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/autoanswer':
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            account_name = (qs.get('account') or [''])[0]
            try:
                val = _run_on_main(_app.apiGetAutoAnswer, account_name)
                self._send_json(200, {'auto_answer': val, 'account': account_name})
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/mute':
            try:
                val = _run_on_main(_app.apiGetMute)
                self._send_json(200, {'muted': val, 'mute_mic': val})
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/mute_speaker':
            try:
                val = _run_on_main(_app.apiGetSpeakerMute)
                self._send_json(200, {'muted': val, 'mute_speaker': val})
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/record_status':
            try:
                status = _run_on_main(_app.apiGetRecordStatus)
                self._send_json(200, status)
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/history':
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            limit = (qs.get('limit') or ['50'])[0]
            try:
                limit = int(limit) if limit else 50
            except ValueError:
                limit = 50
            try:
                items = _run_on_main(_app.apiGetHistory, limit)
                self._send_json(200, {'history': items})
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/fastdial':
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            account_name = (qs.get('account') or [''])[0]
            if not account_name and getattr(_app, 'accList', None):
                account_name = _app.accList[0].cfg.name if _app.accList else ''
            try:
                items = _run_on_main(_app.apiGetBuddies, account_name)
                if items is None:
                    self._send_error_json(404, 'Account not found')
                    return
                self._send_json(200, {'account': account_name, 'fastdial': items})
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/contacts':
            try:
                items = _run_on_main(_app.apiGetContacts)
                self._send_json(200, {'contacts': items})
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/volume':
            try:
                volume = _run_on_main(_app.apiGetVolume)
                self._send_json(200, volume)
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/video':
            try:
                video = _run_on_main(_app.apiGetVideo)
                self._send_json(200, video)
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/call/info':
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            account_name = (qs.get('account') or [''])[0]
            call_id = (qs.get('call_id') or [''])[0]
            try:
                info = _run_on_main(_app.apiGetCallInfo, account_name if account_name else None, int(call_id) if call_id.isdigit() else None)
                if info:
                    self._send_json(200, info)
                else:
                    self._send_error_json(404, 'Call not found')
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/contacts/export':
            try:
                import tempfile
                import os
                with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.csv', encoding='utf-8') as tmp:
                    tmp_path = tmp.name
                count = _run_on_main(_app.apiExportContacts, tmp_path)
                if count >= 0:
                    with open(tmp_path, 'rb') as f:
                        content = f.read()
                    os.unlink(tmp_path)
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/csv; charset=utf-8')
                    self.send_header('Content-Disposition', 'attachment; filename="contacts.csv"')
                    self.send_header('Content-Length', len(content))
                    self.end_headers()
                    self.wfile.write(content)
                else:
                    self._send_error_json(500, 'Export failed')
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        if path == '/api/chat/history':
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            account_name = (qs.get('account') or [''])[0]
            number = (qs.get('number') or [''])[0]
            limit = int((qs.get('limit') or ['50'])[0]) if (qs.get('limit') or ['50'])[0].isdigit() else 50
            if not account_name or not number:
                self._send_error_json(400, 'Missing account or number')
                return
            try:
                items = _run_on_main(_app.apiGetChatHistory, account_name, number, limit)
                self._send_json(200, {'history': items})
            except Exception as e:
                self._send_error_json(500, str(e))
            return
        self._send_error_json(404, 'Not found')

    def do_POST(self):
        if self._reject_request(post=True):
            return
        path = urllib.parse.urlparse(self.path).path
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length).decode('utf-8') if length else '{}'
        try:
            data = json.loads(body) if body.strip() else {}
        except ValueError:
            self._send_error_json(400, 'Invalid JSON')
            return

        if path == '/api/call':
            account = data.get('account') or (getattr(_app, 'accList', None) and _app.accList[0].cfg.name) or ''
            number = data.get('number', '')
            if not number:
                self._send_error_json(400, 'Missing number')
                return
            try:
                ok = _run_on_main(_app.apiMakeCall, account, number)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/hangup':
            try:
                ok = _run_on_main(_app.apiHangup)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/answer':
            try:
                ok = _run_on_main(_app.apiAnswer)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/mute':
            muted = data.get('muted') if isinstance(data, dict) else None
            try:
                if muted is True:
                    ok = _run_on_main(_app.apiSetMute, True)
                elif muted is False:
                    ok = _run_on_main(_app.apiSetMute, False)
                else:
                    ok = _run_on_main(_app.apiToggleMute)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/mute_speaker':
            muted = data.get('muted') if isinstance(data, dict) else None
            try:
                if muted is True:
                    ok = _run_on_main(_app.apiSetSpeakerMute, True)
                elif muted is False:
                    ok = _run_on_main(_app.apiSetSpeakerMute, False)
                else:
                    ok = False
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/record':
            try:
                ok = _run_on_main(_app.apiToggleRecord)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/dnd':
            account_name = data.get('account') or (getattr(_app, 'accList', None) and _app.accList[0].cfg.name) or ''
            enabled = data.get('enabled', data.get('dnd', False))
            try:
                ok = _run_on_main(_app.apiSetDnd, account_name, enabled)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/autoanswer':
            account_name = data.get('account') or (getattr(_app, 'accList', None) and _app.accList[0].cfg.name) or ''
            enabled = data.get('enabled', data.get('auto_answer', False))
            try:
                ok = _run_on_main(_app.apiSetAutoAnswer, account_name, enabled)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/account/select':
            account_name = data.get('account', '')
            try:
                ok = _run_on_main(_app.apiSelectAccount, account_name)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/account/register':
            account_name = data.get('account', '') or (getattr(_app, 'accList', None) and _app.accList and _app.accList[0].cfg.name) or ''
            if not account_name:
                self._send_error_json(400, 'Missing account')
                return
            try:
                ok = _run_on_main(_app.apiRegister, account_name)
                self._send_json(200, {'ok': ok})
                if _app and getattr(_app, 'api_config', None):
                    send_event(_app, 'account_registered' if ok else 'account_register_fail', account=account_name)
            except Exception as e:
                if _app and getattr(_app, 'api_config', None):
                    send_event(_app, 'account_register_fail', account=account_name, error=str(e))
                self._send_error_json(500, str(e))
            return

        if path == '/api/account/unregister':
            account_name = data.get('account', '') or (getattr(_app, 'accList', None) and _app.accList and _app.accList[0].cfg.name) or ''
            if not account_name:
                self._send_error_json(400, 'Missing account')
                return
            try:
                ok = _run_on_main(_app.apiUnregister, account_name)
                self._send_json(200, {'ok': ok})
                if _app and getattr(_app, 'api_config', None):
                    send_event(_app, 'account_unregistered' if ok else 'account_unregister_fail', account=account_name)
            except Exception as e:
                if _app and getattr(_app, 'api_config', None):
                    send_event(_app, 'account_unregister_fail', account=account_name, error=str(e))
                self._send_error_json(500, str(e))
            return

        if path == '/api/account/status':
            account_name = data.get('account', '') or (getattr(_app, 'accList', None) and _app.accList and _app.accList[0].cfg.name) or ''
            status = (data.get('status') or 'online').strip().lower()
            if status not in ('online', 'invisible', 'away', 'busy'):
                self._send_error_json(400, 'status must be one of: online, invisible, away, busy')
                return
            if not account_name:
                self._send_error_json(400, 'Missing account')
                return
            try:
                ok = _run_on_main(_app.apiSetPresence, account_name, status)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/account/remove':
            account_name = data.get('account', '')
            try:
                ok = _run_on_main(_app.apiRemoveAccount, account_name)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/account/add':
            # Передаём весь data как config_dict (передать позиционно: _run_on_main не поддерживает kwargs)
            acc_name = data.get('name') or data.get('reg_server') or ''
            try:
                ok = _run_on_main(_app.apiAddAccount, None, None, 5060, '', '', data)
                self._send_json(200, {'ok': ok})
                if _app and getattr(_app, 'api_config', None):
                    evt_name = 'account_add_ok' if ok else 'account_add_fail'
                    if ok and not acc_name and getattr(_app, 'accList', None) and _app.accList:
                        acc_name = _app.accList[-1].cfg.name
                    send_event(_app, evt_name, account=acc_name or '')
            except Exception as e:
                if _app and getattr(_app, 'api_config', None):
                    send_event(_app, 'account_add_fail', account=acc_name, error=str(e))
                self._send_error_json(500, str(e))
            return

        if path == '/api/account/edit':
            account_name = data.get('account') or data.get('name', '')
            if not account_name:
                self._send_error_json(400, 'Missing account name')
                return
            try:
                ok = _run_on_main(_app.apiEditAccount, account_name, data)
                self._send_json(200, {'ok': ok})
                if _app and getattr(_app, 'api_config', None):
                    send_event(_app, 'account_edit_ok' if ok else 'account_edit_fail', account=account_name)
            except Exception as e:
                if _app and getattr(_app, 'api_config', None):
                    send_event(_app, 'account_edit_fail', account=account_name, error=str(e))
                self._send_error_json(500, str(e))
            return

        if path == '/api/reject':
            try:
                ok = _run_on_main(_app.apiReject)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/hold':
            hold = data.get('hold', data.get('enabled', True))
            try:
                ok = _run_on_main(_app.apiHold, bool(hold))
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/conference':
            account_name = data.get('account') or ''
            try:
                ok = _run_on_main(_app.apiConference, account_name if account_name else None)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/dtmf':
            digits = data.get('digits', data.get('digit', ''))
            try:
                ok = _run_on_main(_app.apiSendDtmf, str(digits) if digits is not None else '')
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/transfer':
            number = data.get('number', data.get('target', ''))
            try:
                ok = _run_on_main(_app.apiTransfer, str(number) if number is not None else '')
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/fastdial':
            account_name = data.get('account') or (getattr(_app, 'accList', None) and _app.accList[0].cfg.name) or ''
            if not account_name:
                self._send_error_json(400, 'Missing account')
                return
            if not (data.get('name') or data.get('number')):
                self._send_error_json(400, 'Missing name or number')
                return
            try:
                ok = _run_on_main(_app.apiAddBuddy, account_name, None, None, 'Speed Dial', data)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/fastdial/edit':
            account_name = data.get('account', '')
            buddy_id = data.get('id')
            if not account_name or buddy_id is None:
                self._send_error_json(400, 'Missing account or id')
                return
            try:
                ok = _run_on_main(_app.apiEditBuddy, account_name, buddy_id, data.get('name'), data.get('number'), data.get('type'), data)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/fastdial/remove':
            account_name = data.get('account', '')
            buddy_id = data.get('id')
            if not account_name or buddy_id is None:
                self._send_error_json(400, 'Missing account or id')
                return
            try:
                ok = _run_on_main(_app.apiRemoveBuddy, account_name, buddy_id)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/contacts':
            name = data.get('name', '')
            number = data.get('number', '')
            if not (name or number):
                self._send_error_json(400, 'Missing name or number')
                return
            try:
                contact_id = _run_on_main(_app.apiAddContact, name, number)
                if contact_id:
                    self._send_json(200, {'ok': True, 'id': contact_id})
                else:
                    self._send_error_json(500, 'Failed to add contact')
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/contacts/edit':
            contact_id = data.get('id')
            if contact_id is None:
                self._send_error_json(400, 'Missing id')
                return
            name = data.get('name')
            number = data.get('number')
            if name is None and number is None:
                self._send_error_json(400, 'Missing name or number')
                return
            try:
                ok = _run_on_main(_app.apiEditContact, contact_id, name, number)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/contacts/remove':
            contact_id = data.get('id')
            if contact_id is None:
                self._send_error_json(400, 'Missing id')
                return
            try:
                ok = _run_on_main(_app.apiRemoveContact, contact_id)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/redial':
            account_name = data.get('account')
            try:
                ok = _run_on_main(_app.apiRedial, account_name)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/volume':
            playback = data.get('playback')
            capture = data.get('capture')
            if playback is None and capture is None:
                self._send_error_json(400, 'Missing playback or capture')
                return
            try:
                ok = _run_on_main(_app.apiSetVolume, playback, capture)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/video':
            enabled = data.get('enabled')
            if enabled is None:
                self._send_error_json(400, 'Missing enabled')
                return
            try:
                ok = _run_on_main(_app.apiSetVideo, bool(enabled))
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/contacts/import':
            # Handle file upload - accept base64 encoded CSV in JSON or multipart
            try:
                import tempfile
                import os
                import base64
                content_type = self.headers.get('Content-Type', '')
                tmp_path = None
                try:
                    if content_type.startswith('multipart/form-data'):
                        # Try to parse multipart (simplified - for production use proper parser)
                        # For now, accept base64 in JSON body
                        if 'file_data' in data:
                            file_data = data.get('file_data', '')
                            if file_data:
                                csv_data = base64.b64decode(file_data)
                                with tempfile.NamedTemporaryFile(mode='wb', delete=False, suffix='.csv') as tmp:
                                    tmp_path = tmp.name
                                    tmp.write(csv_data)
                        else:
                            self._send_error_json(400, 'Missing file_data (base64 encoded CSV)')
                            return
                    elif 'file_data' in data:
                        # Base64 encoded CSV in JSON
                        file_data = data.get('file_data', '')
                        if file_data:
                            csv_data = base64.b64decode(file_data)
                            with tempfile.NamedTemporaryFile(mode='wb', delete=False, suffix='.csv') as tmp:
                                tmp_path = tmp.name
                                tmp.write(csv_data)
                        else:
                            self._send_error_json(400, 'Missing file_data')
                            return
                    else:
                        self._send_error_json(400, 'Expected file_data (base64) or multipart/form-data')
                        return
                    # Import contacts
                    if tmp_path:
                        count = _run_on_main(_app.apiImportContacts, tmp_path)
                        os.unlink(tmp_path)
                        if count >= 0:
                            self._send_json(200, {'ok': True, 'imported': count})
                        else:
                            self._send_error_json(500, 'Import failed')
                    else:
                        self._send_error_json(500, 'Failed to create temp file')
                finally:
                    if tmp_path and os.path.exists(tmp_path):
                        try:
                            os.unlink(tmp_path)
                        except Exception:
                            log.swallowed()
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        if path == '/api/chat/send':
            account_name = data.get('account')
            number = data.get('number')
            message = data.get('message')
            if not account_name or not number or not message:
                self._send_error_json(400, 'Missing account, number or message')
                return
            try:
                ok = _run_on_main(_app.apiSendChatMessage, account_name, number, message)
                self._send_json(200, {'ok': ok})
            except Exception as e:
                self._send_error_json(500, str(e))
            return

        self._send_error_json(404, 'Not found')

    def do_DELETE(self):
        """Handle DELETE requests for removing history entries."""
        if not _check_token(self):
            self._send_error_json(401, 'Invalid or missing token')
            return
        path = urllib.parse.urlparse(self.path).path
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        
        if path == '/api/history':
            entry_id = (qs.get('id') or [''])[0]
            if entry_id:
                # Удалить одну запись по id
                try:
                    cid = int(entry_id)
                    ok = _run_on_main(_app.apiRemoveHistoryEntry, cid)
                    if ok:
                        self._send_json(200, {'ok': True, 'id': cid})
                    else:
                        self._send_error_json(404, 'History entry not found')
                except ValueError:
                    self._send_error_json(400, 'Invalid id')
                except Exception as e:
                    self._send_error_json(500, str(e))
            else:
                # Удалить все записи
                try:
                    ok = _run_on_main(_app.apiClearHistory)
                    if ok:
                        self._send_json(200, {'ok': True, 'cleared': True})
                    else:
                        self._send_error_json(500, 'Failed to clear history')
                except Exception as e:
                    self._send_error_json(500, str(e))
            return
        
        self._send_error_json(404, 'Not found')

    def log_message(self, format, *args):
        pass  # reduce noise; optional: print to app log


def _active_poller():
    """Active mode: poll URL periodically and execute returned commands."""
    while _api_config and _api_config.active_enabled and _app and not getattr(_app, 'quitting', True):
        url = (_api_config.active_url or '').strip()
        if not url:
            time.sleep(max(1, _api_config.active_interval_sec))
            continue
        try:
            req = urllib.request.Request(url)
            if _api_config.token:
                req.add_header('X-API-Token', _api_config.token)
            ctx = None
            if url.lower().startswith('https') and not getattr(_api_config, 'active_ssl_verify', True):
                ctx = ssl._create_unverified_context()
            with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
                raw = resp.read().decode('utf-8')
                data = json.loads(raw)
        except Exception:
            time.sleep(max(1, _api_config.active_interval_sec))
            continue

        commands = data.get('commands') or data.get('command')
        if isinstance(commands, dict):
            commands = [commands]
        if not isinstance(commands, list):
            time.sleep(max(1, _api_config.active_interval_sec))
            continue

        for cmd in commands:
            if not isinstance(cmd, dict):
                continue
            action = (cmd.get('action') or cmd.get('command') or '').strip().lower()
            # При добавлении нового action добавь его в test/test_tr069.py в TR069_ACTIONS_TEMPLATE
            try:
                if action == 'call':
                    acc = cmd.get('account', '')
                    num = cmd.get('number', '')
                    if num:
                        _run_on_main(_app.apiMakeCall, acc, num)
                elif action == 'hangup':
                    _run_on_main(_app.apiHangup)
                elif action == 'answer':
                    _run_on_main(_app.apiAnswer)
                elif action == 'mute':
                    m = cmd.get('muted')
                    if m is True:
                        _run_on_main(_app.apiSetMute, True)
                    elif m is False:
                        _run_on_main(_app.apiSetMute, False)
                    else:
                        _run_on_main(_app.apiToggleMute)
                elif action == 'mute_speaker':
                    m = cmd.get('muted')
                    if m is True:
                        _run_on_main(_app.apiSetSpeakerMute, True)
                    elif m is False:
                        _run_on_main(_app.apiSetSpeakerMute, False)
                elif action == 'record':
                    _run_on_main(_app.apiToggleRecord)
                elif action == 'dnd':
                    acc = cmd.get('account', '')
                    en = cmd.get('enabled', cmd.get('dnd', True))
                    _run_on_main(_app.apiSetDnd, acc, en)
                elif action == 'autoanswer':
                    acc = cmd.get('account', '')
                    en = cmd.get('enabled', cmd.get('auto_answer', True))
                    _run_on_main(_app.apiSetAutoAnswer, acc, en)
                elif action == 'account_select':
                    acc = cmd.get('account', '')
                    if acc:
                        _run_on_main(_app.apiSelectAccount, acc)
                elif action == 'account_register':
                    acc = cmd.get('account', '')
                    if acc:
                        try:
                            ok = _run_on_main(_app.apiRegister, acc)
                            send_event(_app, 'account_registered' if ok else 'account_register_fail', account=acc)
                        except Exception as e:
                            send_event(_app, 'account_register_fail', account=acc, error=str(e))
                elif action == 'account_unregister':
                    acc = cmd.get('account', '')
                    if acc:
                        try:
                            ok = _run_on_main(_app.apiUnregister, acc)
                            send_event(_app, 'account_unregistered' if ok else 'account_unregister_fail', account=acc)
                        except Exception as e:
                            send_event(_app, 'account_unregister_fail', account=acc, error=str(e))
                elif action in ('account_status', 'presence'):
                    acc = cmd.get('account', '')
                    st = (cmd.get('status') or 'online').strip().lower()
                    if acc and st in ('online', 'invisible', 'away', 'busy'):
                        _run_on_main(_app.apiSetPresence, acc, st)
                elif action == 'account_remove':
                    acc = cmd.get('account', '')
                    if acc:
                        _run_on_main(_app.apiRemoveAccount, acc)
                elif action == 'account_add':
                    # Передаём весь cmd как config_dict (позиционно: _run_on_main не поддерживает kwargs)
                    if cmd.get('name') or cmd.get('reg_server') or cmd.get('regServer'):
                        try:
                            ok = _run_on_main(_app.apiAddAccount, None, None, 5060, '', '', cmd)
                            acc_name = cmd.get('name') or ''
                            if ok and not acc_name and getattr(_app, 'accList', None) and _app.accList:
                                acc_name = _app.accList[-1].cfg.name
                            send_event(_app, 'account_add_ok' if ok else 'account_add_fail', account=acc_name or '')
                        except Exception as e:
                            send_event(_app, 'account_add_fail', account=cmd.get('name') or '', error=str(e))
                elif action == 'account_edit':
                    acc = cmd.get('account') or cmd.get('name', '')
                    if acc:
                        try:
                            ok = _run_on_main(_app.apiEditAccount, acc, cmd)
                            send_event(_app, 'account_edit_ok' if ok else 'account_edit_fail', account=acc)
                        except Exception as e:
                            send_event(_app, 'account_edit_fail', account=acc, error=str(e))
                elif action == 'fastdial_list':
                    acc = cmd.get('account', '')
                    if acc:
                        try:
                            items = _run_on_main(_app.apiGetBuddies, acc)
                            if items is not None:
                                send_event(_app, 'fastdial_list', account=acc, fastdial=items)
                        except Exception:
                            log.swallowed()
                elif action == 'fastdial_add':
                    acc = cmd.get('account', '')
                    if acc and (cmd.get('name') or cmd.get('number')):
                        _run_on_main(_app.apiAddBuddy, acc, None, None, 'Speed Dial', cmd)
                elif action == 'fastdial_edit':
                    acc = cmd.get('account', '')
                    bid = cmd.get('id')
                    if acc and bid is not None:
                        _run_on_main(_app.apiEditBuddy, acc, bid, cmd.get('name'), cmd.get('number'), cmd.get('type'), cmd)
                elif action == 'fastdial_remove':
                    acc = cmd.get('account', '')
                    bid = cmd.get('id')
                    if acc and bid is not None:
                        _run_on_main(_app.apiRemoveBuddy, acc, bid)
                elif action == 'reject':
                    _run_on_main(_app.apiReject)
                elif action == 'hold':
                    hold = cmd.get('hold', cmd.get('enabled', True))
                    _run_on_main(_app.apiHold, bool(hold))
                elif action == 'conference':
                    acc = cmd.get('account', '')
                    _run_on_main(_app.apiConference, acc or None)
                elif action == 'dtmf':
                    digits = cmd.get('digits', cmd.get('digit', ''))
                    if digits is not None:
                        _run_on_main(_app.apiSendDtmf, str(digits))
                elif action == 'transfer':
                    number = cmd.get('number', cmd.get('target', ''))
                    if number:
                        _run_on_main(_app.apiTransfer, str(number))
                elif action == 'contacts_list':
                    try:
                        items = _run_on_main(_app.apiGetContacts)
                        send_event(_app, 'contacts_list', contacts=items)
                    except Exception:
                        log.swallowed()
                elif action in ('call_history', 'history'):
                    limit = cmd.get('limit', 50)
                    try:
                        items = _run_on_main(_app.apiGetHistory, limit)
                        send_event(_app, 'call_history', history=items, limit=limit)
                    except Exception:
                        log.swallowed()
                elif action == 'history_remove':
                    entry_id = cmd.get('id')
                    if entry_id is not None:
                        try:
                            _run_on_main(_app.apiRemoveHistoryEntry, entry_id)
                        except Exception:
                            log.swallowed()
                elif action == 'history_clear':
                    try:
                        _run_on_main(_app.apiClearHistory)
                    except Exception:
                        log.swallowed()
                elif action == 'record_status':
                    try:
                        status = _run_on_main(_app.apiGetRecordStatus)
                        send_event(_app, 'record_status', **status)
                    except Exception:
                        log.swallowed()
                elif action == 'redial':
                    acc = cmd.get('account', '')
                    _run_on_main(_app.apiRedial, acc if acc else None)
                elif action == 'volume_get':
                    try:
                        volume = _run_on_main(_app.apiGetVolume)
                        send_event(_app, 'volume_status', **volume)
                    except Exception:
                        log.swallowed()
                elif action == 'volume_set':
                    playback = cmd.get('playback')
                    capture = cmd.get('capture')
                    if playback is not None or capture is not None:
                        _run_on_main(_app.apiSetVolume, playback, capture)
                elif action == 'video_get':
                    try:
                        video = _run_on_main(_app.apiGetVideo)
                        send_event(_app, 'video_status', **video)
                    except Exception:
                        log.swallowed()
                elif action == 'video_set':
                    enabled = cmd.get('enabled', True)
                    _run_on_main(_app.apiSetVideo, bool(enabled))
                elif action == 'call_info':
                    acc = cmd.get('account', '')
                    cid = cmd.get('call_id')
                    try:
                        info = _run_on_main(_app.apiGetCallInfo, acc if acc else None, int(cid) if cid is not None else None)
                        if info:
                            send_event(_app, 'call_info', **info)
                    except Exception:
                        log.swallowed()
                elif action == 'contacts_import':
                    # Import from file path (server should provide file path)
                    file_path = cmd.get('file_path', '')
                    if file_path:
                        _run_on_main(_app.apiImportContacts, file_path)
                elif action == 'contacts_export':
                    # Export to file path
                    file_path = cmd.get('file_path', '')
                    if file_path:
                        _run_on_main(_app.apiExportContacts, file_path)
                elif action == 'chat_send':
                    acc = cmd.get('account', '')
                    number = cmd.get('number', '')
                    message = cmd.get('message', '')
                    if acc and number and message:
                        _run_on_main(_app.apiSendChatMessage, acc, number, message)
                elif action == 'chat_history':
                    acc = cmd.get('account', '')
                    number = cmd.get('number', '')
                    limit = cmd.get('limit', 50)
                    if acc and number:
                        try:
                            items = _run_on_main(_app.apiGetChatHistory, acc, number, limit)
                            send_event(_app, 'chat_history', account=acc, number=number, history=items, limit=limit)
                        except Exception:
                            log.swallowed()
                elif action == 'contact_add':
                    name = cmd.get('name', '')
                    number = cmd.get('number', '')
                    if name or number:
                        _run_on_main(_app.apiAddContact, name, number)
                elif action == 'contact_edit':
                    cid = cmd.get('id')
                    if cid is not None:
                        _run_on_main(_app.apiEditContact, cid, cmd.get('name'), cmd.get('number'))
                elif action == 'contact_remove':
                    cid = cmd.get('id')
                    if cid is not None:
                        _run_on_main(_app.apiRemoveContact, cid)
                elif action == 'get_accounts':
                    try:
                        status = _run_on_main(_app.apiGetStatus)
                        send_event(_app, "accounts", accounts=status.get('accounts', []))
                    except Exception:
                        log.swallowed()
            except Exception:
                log.swallowed()

        time.sleep(max(1, _api_config.active_interval_sec))


def start_api(app, api_config):
    """Start passive server and/or active poller. Call from main thread after app is ready."""
    global _app, _api_config
    _app = app
    _api_config = api_config
    app.api_config = api_config  # for send_event() from account/application

    import queue
    app._api_queue = queue.Queue()

    if api_config.passive_enabled:
        if api_config.ensure_token():
            # Без токена passive API не работает: генерируем и сохраняем, токен виден в Settings -> REST API
            api_config.save()
            log.logger.warning('REST API token was empty: generated a new one (see Settings -> REST API)')
        host = api_config.passive_host or '127.0.0.1'
        port = int(api_config.passive_port) if api_config.passive_port else 8765
        try:
            server = HTTPServer((host, port), ApiHandler)
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
        except Exception as e:
            log.logger.error('REST API server failed on %s:%s: %s', host, port, e)
            log.debug_print('REST API server failed:', e)

    if api_config.active_enabled and api_config.active_url:
        t = threading.Thread(target=_active_poller, daemon=True)
        t.start()
