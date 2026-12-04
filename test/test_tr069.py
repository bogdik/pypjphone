# -*- coding: utf-8 -*-
"""
Тест TR-069 (active mode): запускает HTTP-сервер, который отдаёт команды софтфону при опросе.
Настройте в софтфоне: Active mode = включён, URL = http://127.0.0.1:PORT/ (этот сервер).
Софтфон будет периодически запрашивать URL и выполнять возвращённые команды.

Теперь сервер интерактивный:
- команды в консоли:
  - tokens      — показать токены (идентификаторы софтфонов) и длину их очередей
  - select X    — выбрать токен по номеру или имени (для последующих команд)
  - commands    — показать очередь команд для выбранного токена

Команды софтфону отправляются как и раньше — по одной при каждом опросе.
"""
import argparse
import ast
import json
import os
import sys
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
import urllib.parse

CONFIG_FILE = os.path.join(os.path.dirname(__file__), 'test_tr069_config.json')


def _parse_config_dict(json_str):
    """Парсит строку как JSON или Python-литерал (одинарные кавычки). Возвращает dict или None."""
    s = (json_str or '').strip()
    if not s:
        return None
    try:
        config = json.loads(s)
        if isinstance(config, dict):
            return config
        # JSON мог распарсить внешние кавычки как строку: "{'a':1}" -> "{'a':1}"
        if isinstance(config, str):
            config = ast.literal_eval(config)
            return config if isinstance(config, dict) else None
    except (json.JSONDecodeError, SyntaxError, ValueError):
        try:
            config = ast.literal_eval(s)
            return config if isinstance(config, dict) else None
        except (SyntaxError, ValueError):
            pass
    return None

# Доступные команды по токену (обновляются при "commands" и при событии accounts)
AVAILABLE_COMMANDS = {}
# Последние известные аккаунты по токену (из события "accounts" от софтфона)
AVAILABLE_ACCOUNTS = {}
# Очередь команд для отправки (то, что реально уйдёт при следующих опросах)
PENDING_COMMANDS = {}
CURRENT_TOKEN = None           # выбранный токен для просмотра / выбора команд
DEFAULT_ACCOUNT = 'default'
DEFAULT_CALL_NUMBER = None
VERBOSE_LOGS = True            # показывать периодические GET-запросы [TR-069]
RECEIVED_EVENTS = []           # последние события от софтфона (для проверки incoming_ignored и др.)
RECEIVED_EVENTS_MAX = 50


def load_config():
    """Загрузить конфигурацию из файла."""
    global VERBOSE_LOGS
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                config = json.load(f)
                if 'verbose_logs' in config:
                    VERBOSE_LOGS = bool(config['verbose_logs'])
    except Exception:
        pass  # Используем значения по умолчанию


def save_config():
    """Сохранить конфигурацию в файл."""
    try:
        config = {
            'verbose_logs': VERBOSE_LOGS
        }
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(config, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def refresh_commands_for_token(token):
    """Обновить список команд для токена по последним известным аккаунтам."""
    if not token:
        return
    accounts = AVAILABLE_ACCOUNTS.get(token) or []
    account_name = (accounts[0].get('name') or DEFAULT_ACCOUNT) if accounts else DEFAULT_ACCOUNT
    call_number = DEFAULT_CALL_NUMBER or '5'
    AVAILABLE_COMMANDS[token] = build_commands(account_name, call_number)


class Tr069Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        # Идентификатор клиента: X-API-Token или ?token=...
        token = self.headers.get('X-API-Token') or ''
        if not token:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            token = (qs.get('token') or [''])[0]
        key = token or 'default'
        # При первом обращении — пустая очередь и базовый набор команд (обновится при "commands")
        if key not in AVAILABLE_COMMANDS:
            refresh_commands_for_token(key)
        if key not in PENDING_COMMANDS:
            PENDING_COMMANDS[key] = []
        queue = PENDING_COMMANDS.get(key, [])
        if not queue:
            body = json.dumps({'commands': []}).encode('utf-8')
        else:
            cmd = queue.pop(0)
            body = json.dumps({'commands': [cmd]}).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', len(body))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        if not VERBOSE_LOGS:
            return  # тихий режим — не показываем периодические GET
        token = self.headers.get('X-API-Token') or ''
        suffix = (' token=%r' % token) if token else ''
        print('[TR-069] %s - %s%s' % (self.address_string(), format % args, suffix))

    def do_POST(self):
        """Принимаем события от софтфона (send_event); обновляем аккаунты из event "accounts".
        События в т.ч.: accounts, account_add_ok, account_remove, incoming_call, incoming_ignored,
        incoming_rejected, incoming_missed, call_answered, outgoing_call, call_ended, dnd_changed, autoanswer_changed, presence_changed, ..."""
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length).decode('utf-8') if length else ''
        token = self.headers.get('X-API-Token') or ''
        try:
            data = json.loads(body) if body.strip() else {}
        except Exception:
            data = body
        print('[EVENT] token=%r from %s -> %s' % (token, self.client_address, data))
        key = token or 'default'
        # Сохраняем для проверки (например incoming_ignored после закрытия окна входящего)
        if isinstance(data, dict) and data.get('event'):
            RECEIVED_EVENTS.append({
                'event': data.get('event'),
                'token': key,
                'payload': {k: v for k, v in data.items() if k not in ('event', 'timestamp')},
                'timestamp': data.get('timestamp', ''),
            })
            while len(RECEIVED_EVENTS) > RECEIVED_EVENTS_MAX:
                RECEIVED_EVENTS.pop(0)
        if isinstance(data, dict) and data.get('event') == 'accounts':
            accs = data.get('accounts') or []
            AVAILABLE_ACCOUNTS[key] = accs
            refresh_commands_for_token(key)
        elif isinstance(data, dict) and data.get('event') == 'account_add_ok':
            name = data.get('account') or ''
            if name and key in AVAILABLE_ACCOUNTS:
                if not any(a.get('name') == name for a in AVAILABLE_ACCOUNTS[key]):
                    AVAILABLE_ACCOUNTS[key] = list(AVAILABLE_ACCOUNTS[key]) + [{'name': name}]
                refresh_commands_for_token(key)
        elif isinstance(data, dict) and data.get('event') == 'account_remove':
            name = data.get('account') or ''
            if name and key in AVAILABLE_ACCOUNTS:
                AVAILABLE_ACCOUNTS[key] = [a for a in AVAILABLE_ACCOUNTS[key] if a.get('name') != name]
                refresh_commands_for_token(key)
        resp = b'OK'
        self.send_response(200)
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Content-Length', len(resp))
        self.end_headers()
        self.wfile.write(resp)


# Единственный источник правды: все TR-069 actions из rest_api._active_poller.
# При добавлении нового action в rest_api.py — добавь сюда запись (иначе command по индексу не найдёт).
# None в account/number подставляется из account_name/call_number в build_commands().
TR069_ACTIONS_TEMPLATE = [
    {'action': 'call', 'account': None, 'number': None},
    {'action': 'answer'},
    {'action': 'reject'},
    {'action': 'hangup'},
    {'action': 'hold', 'hold': True},  # hold: true|false
    {'action': 'dtmf', 'digits': '1'},  # digits: string
    {'action': 'mute', 'muted': True},  # muted: true|false
    {'action': 'mute_speaker', 'muted': True},  # muted: true|false
    {'action': 'record'},
    {'action': 'transfer', 'number': None},
    {'action': 'dnd', 'account': None, 'enabled': True},  # enabled: true|false
    {'action': 'autoanswer', 'account': None, 'enabled': True},  # enabled: true|false
    {'action': 'get_accounts'},
    {'action': 'account_select', 'account': None},
    {'action': 'account_register', 'account': None},
    {'action': 'account_unregister', 'account': None},
    {'action': 'account_status', 'account': None, 'status': 'online'},  # status: online|invisible|away|busy
    {'action': 'account_remove', 'account': None},
    {'action': 'account_add', 'account': None, 'name': 'acc1', 'reg_server': 'sip.example.com', 'reg_port': 5060, 'username': 'user', 'password': 'pass'},
    {'action': 'account_edit', 'account': None, 'reg_server': 'sip.example.com', 'reg_port': 5060},
    {'action': 'fastdial_list', 'account': None},
    {'action': 'fastdial_add', 'account': None, 'name': 'Fast1', 'number': '100', 'type': 'Speed Dial'},
    {'action': 'fastdial_edit', 'account': None, 'id': 0},
    {'action': 'fastdial_remove', 'account': None, 'id': 0},
    {'action': 'contacts_list'},
    {'action': 'contact_add', 'name': 'Contact1', 'number': '123'},
    {'action': 'contact_edit', 'id': 1, 'name': 'Contact1 Updated'},
    {'action': 'contact_remove', 'id': 1},
    {'action': 'call_history', 'limit': 50},  # limit: number
    {'action': 'history_remove', 'id': 1},  # id: number
    {'action': 'history_clear'},
    {'action': 'record_status'},
    {'action': 'redial', 'account': None},  # account: optional
    {'action': 'volume_get'},
    {'action': 'volume_set', 'playback': 50, 'capture': 50},  # playback, capture: 0-100
    {'action': 'video_get'},
    {'action': 'video_set', 'enabled': True},  # enabled: true|false
    {'action': 'call_info', 'account': None, 'call_id': None},  # account, call_id: optional
    {'action': 'contacts_import', 'file_path': '/path/to/file.csv'},  # file_path: string
    {'action': 'contacts_export', 'file_path': '/path/to/file.csv'},  # file_path: string
    {'action': 'chat_send', 'account': None, 'number': '123', 'message': 'Hello'},  # account, number, message: required
    {'action': 'chat_history', 'account': None, 'number': '123', 'limit': 50},  # account, number: required, limit: optional
]


def build_commands(account_name, call_number=None):
    """Список команд для выбора по индексу (command <idx>). Данные из TR069_ACTIONS_TEMPLATE."""
    number = call_number or '5'
    cmds = []
    for t in TR069_ACTIONS_TEMPLATE:
        c = {}
        for k, v in t.items():
            if v is None and k == 'account':
                c[k] = account_name
            elif v is None and k == 'number':
                c[k] = number
            else:
                c[k] = v
        cmds.append(c)
    return cmds


def cli_loop():
    """Простейший интерактивный CLI для управления тестовым сервером."""
    global CURRENT_TOKEN, VERBOSE_LOGS
    print('TR-069 CLI: команды — tokens | select <idx|token> | commands | command <idx> [arg] | events [N] | verbose <true|false> | help | exit')
    while True:
        try:
            line = input('tr069> ').strip()
        except EOFError:
            return
        if not line:
            continue
        parts = line.split()
        cmd = parts[0].lower()
        if cmd in ('exit', 'quit'):
            print('CLI exit (сервер продолжает работать, остановка Ctrl+C в основном окне).')
            return
        if cmd in ('help', '?'):
            print('Доступные команды:')
            print('  tokens              - список токенов и кол-во доступных команд')
            print('  select <idx|token>  - выбрать токен по номеру (из tokens) или имени')
            print('  commands            - показать список ДОСТУПНЫХ команд для выбранного токена')
            print('  command <idx> [arg] - добавить команду по индексу (для call/transfer arg = номер)')
            print('  command <action> [args] - добавить команду по имени:')
            print('    command dnd false [account] | command autoanswer true [account]')
            print('    command hold false | command mute true | command mute_speaker false')
            print('    command call 12345 [account] | command transfer 12345 | command dtmf 123#')
            print('    command account_select account_name | command account_register account_name | command account_unregister account_name')
            print('    command account_status account_name online|invisible|away|busy | command account_remove account_name')
            print('    command account_add \'{"name": "...", "reg_server": "...", "username": "...", "password": "...", ...}\'')
            print('    command account_edit account_name \'{"reg_server": "...", "username": "...", ...}\'')
            print('    command fastdial_list account_name | command fastdial_add account_name \'{"name":"...","number":"...","type":"Speed Dial"}\'')
            print('    command fastdial_edit account_name id \'{"name":"...","number":"...","type":"..."}\' | command fastdial_remove account_name id')
            print('    command contacts_list | command contact_add \'{"name":"...","number":"..."}\'')
            print('    command contact_edit id \'{"name":"...","number":"..."}\' | command contact_remove id')
            print('    command call_history [limit] | command history [limit]')
            print('    command history_remove id | command history_clear')
            print('    command record_status')
            print('    command redial [account] | command volume_get | command volume_set playback capture')
            print('    command video_get | command video_set true|false')
            print('    command call_info [account] [call_id]')
            print('    command contacts_import file_path | command contacts_export file_path')
            print('    command chat_send account number message | command chat_history account number [limit]')
            print('    command record | command hangup | command answer | command reject')
            print('  events [N]       - показать последние N событий (по умол. 20): incoming_call, incoming_ignored, call_answered, ...')
            print('  verbose <true|false> - включить/отключить вывод периодических GET [TR-069]')
            continue
        if cmd == 'events':
            n = 20
            if len(parts) >= 2 and parts[1].isdigit():
                n = max(1, min(int(parts[1]), len(RECEIVED_EVENTS)))
            if not RECEIVED_EVENTS:
                print('Событий пока нет (ожидаются POST от софтфона: incoming_call, incoming_ignored, call_answered, ...).')
                continue
            show = RECEIVED_EVENTS[-n:]
            print('Последние %d событий (всего %d):' % (len(show), len(RECEIVED_EVENTS)))
            for i, ev in enumerate(show):
                print('  %s  event=%r  token=%r  %s' % (ev.get('timestamp', '')[:19], ev.get('event'), ev.get('token'), ev.get('payload', {})))
            continue
        if cmd == 'verbose' and len(parts) >= 2:
            global VERBOSE_LOGS
            arg = parts[1].lower()
            if arg == 'true':
                VERBOSE_LOGS = True
                save_config()
                print('Режим verbose: периодические GET-запросы выводятся.')
            elif arg == 'false':
                VERBOSE_LOGS = False
                save_config()
                print('Тихий режим: периодические GET-запросы не выводятся.')
            else:
                print('verbose ожидает true или false, пример: verbose false')
            continue
        if cmd == 'tokens':
            if not AVAILABLE_COMMANDS:
                print('Токенов пока нет (ожидаются запросы от софтфонов).')
                continue
            print('Токены:')
            for i, (tok, cmds) in enumerate(AVAILABLE_COMMANDS.items()):
                pend = len(PENDING_COMMANDS.get(tok, []))
                marker = ' *' if tok == CURRENT_TOKEN else ''
                print('  [%d] %r : %d доступных, %d в очереди%s'
                      % (i, tok, len(cmds), pend, marker))
            continue
        if cmd == 'select' and len(parts) >= 2:
            arg = parts[1]
            # выбор по индексу
            if arg.isdigit():
                idx = int(arg)
                items = list(AVAILABLE_COMMANDS.keys())
                if 0 <= idx < len(items):
                    CURRENT_TOKEN = items[idx]
                    print('Выбран токен по индексу [%d]: %r' % (idx, CURRENT_TOKEN))
                else:
                    print('Нет токена с индексом', idx)
            else:
                if arg in AVAILABLE_COMMANDS:
                    CURRENT_TOKEN = arg
                    print('Выбран токен по имени:', CURRENT_TOKEN)
                else:
                    print('Токен не найден:', arg)
            continue
        if cmd == 'commands':
            if not CURRENT_TOKEN:
                print('Сначала выберите токен: команда "tokens", затем "select <idx|token>".')
                continue
            refresh_commands_for_token(CURRENT_TOKEN)
            cmds = AVAILABLE_COMMANDS.get(CURRENT_TOKEN)
            if not cmds:
                print('Для токена %r доступных команд пока нет.' % CURRENT_TOKEN)
                continue
            accounts = AVAILABLE_ACCOUNTS.get(CURRENT_TOKEN) or []
            acc_info = (' (аккаунт: %s)' % accounts[0].get('name')) if accounts else (' (аккаунт: %s, отправьте get_accounts для актуального списка)' % DEFAULT_ACCOUNT)
            print('Доступные команды для токена %r%s:' % (CURRENT_TOKEN, acc_info))
            for i, c in enumerate(cmds):
                print('  %2d: %s' % (i, c))
            continue
        if cmd == 'command' and len(parts) >= 2:
            if not CURRENT_TOKEN:
                print('Сначала выберите токен: команда "tokens", затем "select <idx|token>".')
                continue
            arg1 = parts[1]
            cmd_obj = None
            
            # Способ 1: по индексу (command 5 [args...])
            if arg1.isdigit():
                idx = int(arg1)
                cmds = AVAILABLE_COMMANDS.get(CURRENT_TOKEN) or []
                if not (0 <= idx < len(cmds)):
                    print('Нет команды с индексом', idx)
                    continue
                base_cmd = cmds[idx]
                cmd_obj = dict(base_cmd)  # копия
                # command <idx> <arg> — для call/transfer использовать arg как номер
                if len(parts) >= 3 and cmd_obj.get('action') in ('call', 'transfer'):
                    cmd_obj['number'] = parts[2]
            
            # Способ 2: по имени действия (command dnd false, command call 12345, ...)
            else:
                action = arg1.lower()
                cmd_obj = {'action': action}
                
                # Парсинг параметров в зависимости от действия
                if action == 'dnd':
                    enabled = parts[2].lower() == 'true' if len(parts) >= 3 else True
                    account = parts[3] if len(parts) >= 4 else DEFAULT_ACCOUNT
                    cmd_obj['enabled'] = enabled
                    cmd_obj['account'] = account
                elif action == 'autoanswer':
                    enabled = parts[2].lower() == 'true' if len(parts) >= 3 else True
                    account = parts[3] if len(parts) >= 4 else DEFAULT_ACCOUNT
                    cmd_obj['enabled'] = enabled
                    cmd_obj['account'] = account
                elif action == 'hold':
                    hold_val = parts[2].lower() == 'true' if len(parts) >= 3 else True
                    cmd_obj['hold'] = hold_val
                elif action == 'mute':
                    muted = parts[2].lower() == 'true' if len(parts) >= 3 else True
                    cmd_obj['muted'] = muted
                elif action == 'mute_speaker':
                    muted = parts[2].lower() == 'true' if len(parts) >= 3 else True
                    cmd_obj['muted'] = muted
                elif action == 'call':
                    number = parts[2] if len(parts) >= 3 else '5'
                    account = parts[3] if len(parts) >= 4 else DEFAULT_ACCOUNT
                    cmd_obj['number'] = number
                    cmd_obj['account'] = account
                elif action == 'transfer':
                    number = parts[2] if len(parts) >= 3 else ''
                    cmd_obj['number'] = number
                elif action == 'dtmf':
                    digits = parts[2] if len(parts) >= 3 else '1'
                    cmd_obj['digits'] = digits
                elif action == 'account_select' or action == 'select_account':
                    account = parts[2] if len(parts) >= 3 else DEFAULT_ACCOUNT
                    cmd_obj['account'] = account
                elif action == 'account_register' or action == 'account_unregister':
                    account = parts[2] if len(parts) >= 3 else DEFAULT_ACCOUNT
                    cmd_obj['account'] = account
                elif action in ('account_status', 'presence'):
                    account = parts[2] if len(parts) >= 3 else DEFAULT_ACCOUNT
                    status = (parts[3] if len(parts) >= 4 else 'online').lower()
                    if status not in ('online', 'invisible', 'away', 'busy'):
                        status = 'online'
                    cmd_obj['account'] = account
                    cmd_obj['status'] = status
                elif action == 'account_remove':
                    account = parts[2] if len(parts) >= 3 else ''
                    cmd_obj['account'] = account
                elif action == 'account_add':
                    # command account_add '{"name": "...", "reg_server": "..."}' или "{'name': '...', 'reg_server': '...'}"
                    if len(parts) < 3:
                        print('account_add требует JSON: command account_add \'{"name": "acc1", "reg_server": "sip.example.com", ...}\'')
                        cmd_obj = None
                    else:
                        json_str = ' '.join(parts[2:])
                        config = _parse_config_dict(json_str)
                        if config is not None:
                            cmd_obj.update(config)
                        else:
                            print('Ошибка: ожидается JSON-объект или Python-словарь (двойные или одинарные кавычки).')
                            cmd_obj = None
                elif action == 'account_edit':
                    if len(parts) < 4:
                        print('account_edit требует имя аккаунта и JSON: command account_edit account_name \'{"reg_server": "sip.example.com", ...}\'')
                        cmd_obj = None
                    else:
                        account_name = parts[2]
                        json_str = ' '.join(parts[3:])
                        config = _parse_config_dict(json_str)
                        if config is not None:
                            cmd_obj['account'] = account_name
                            cmd_obj.update(config)
                        else:
                            print('Ошибка: ожидается JSON-объект или Python-словарь.')
                            cmd_obj = None
                elif action == 'fastdial_list':
                    account_name = parts[2] if len(parts) >= 3 else DEFAULT_ACCOUNT
                    cmd_obj['account'] = account_name
                elif action == 'fastdial_add':
                    if len(parts) < 4:
                        print('fastdial_add: command fastdial_add account_name \'{"name":"...","number":"...","type":"Speed Dial"}\'')
                        cmd_obj = None
                    else:
                        account_name = parts[2]
                        json_str = ' '.join(parts[3:])
                        config = _parse_config_dict(json_str)
                        if config is not None:
                            cmd_obj['account'] = account_name
                            cmd_obj.update(config)
                        else:
                            print('Ошибка: ожидается JSON-объект или Python-словарь.')
                            cmd_obj = None
                elif action == 'fastdial_edit':
                    if len(parts) < 5:
                        print('fastdial_edit: command fastdial_edit account_name id \'{"name":"...","number":"...","type":"..."}\'')
                        cmd_obj = None
                    else:
                        account_name = parts[2]
                        try:
                            buddy_id = int(parts[3])
                        except ValueError:
                            buddy_id = parts[3]
                        json_str = ' '.join(parts[4:])
                        config = _parse_config_dict(json_str)
                        if config is not None:
                            cmd_obj['account'] = account_name
                            cmd_obj['id'] = buddy_id
                            cmd_obj.update(config)
                        else:
                            print('Ошибка: ожидается JSON-объект или Python-словарь.')
                            cmd_obj = None
                elif action == 'fastdial_remove':
                    account_name = parts[2] if len(parts) >= 3 else ''
                    buddy_id = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else (parts[3] if len(parts) >= 4 else None)
                    cmd_obj['account'] = account_name
                    cmd_obj['id'] = buddy_id
                    if buddy_id is None:
                        print('fastdial_remove: command fastdial_remove account_name id')
                        cmd_obj = None
                elif action == 'contacts_list':
                    # без параметров
                    pass
                elif action == 'contact_add':
                    if len(parts) < 3:
                        print('contact_add: command contact_add \'{"name":"...","number":"..."}\'')
                        cmd_obj = None
                    else:
                        json_str = ' '.join(parts[2:])
                        config = _parse_config_dict(json_str)
                        if config is not None:
                            cmd_obj.update(config)
                        else:
                            print('Ошибка: ожидается JSON-объект или Python-словарь.')
                            cmd_obj = None
                elif action == 'contact_edit':
                    if len(parts) < 4:
                        print('contact_edit: command contact_edit id \'{"name":"...","number":"..."}\'')
                        cmd_obj = None
                    else:
                        try:
                            contact_id = int(parts[2])
                        except ValueError:
                            print('Ошибка: id должен быть числом.')
                            cmd_obj = None
                        else:
                            json_str = ' '.join(parts[3:])
                            config = _parse_config_dict(json_str)
                            if config is not None:
                                cmd_obj['id'] = contact_id
                                cmd_obj.update(config)
                            else:
                                print('Ошибка: ожидается JSON-объект или Python-словарь.')
                                cmd_obj = None
                elif action == 'contact_remove':
                    if len(parts) < 3:
                        print('contact_remove: command contact_remove id')
                        cmd_obj = None
                    else:
                        try:
                            contact_id = int(parts[2])
                            cmd_obj['id'] = contact_id
                        except ValueError:
                            print('Ошибка: id должен быть числом.')
                            cmd_obj = None
                elif action in ('call_history', 'history'):
                    if len(parts) >= 3:
                        try:
                            limit = int(parts[2])
                            cmd_obj['limit'] = limit
                        except ValueError:
                            print('Ошибка: limit должен быть числом.')
                            cmd_obj = None
                    else:
                        # limit по умолчанию уже в шаблоне (50)
                        pass
                elif action == 'history_remove':
                    if len(parts) < 3:
                        print('history_remove: command history_remove id')
                        cmd_obj = None
                    else:
                        try:
                            entry_id = int(parts[2])
                            cmd_obj['id'] = entry_id
                        except ValueError:
                            print('Ошибка: id должен быть числом.')
                            cmd_obj = None
                elif action == 'history_clear':
                    # без параметров
                    pass
                elif action == 'record_status':
                    # без параметров
                    pass
                elif action == 'redial':
                    account = parts[2] if len(parts) >= 3 else DEFAULT_ACCOUNT
                    cmd_obj['account'] = account
                elif action == 'volume_get':
                    # без параметров
                    pass
                elif action == 'volume_set':
                    if len(parts) < 4:
                        print('volume_set: command volume_set playback capture (0-100)')
                        cmd_obj = None
                    else:
                        try:
                            playback = int(parts[2])
                            capture = int(parts[3])
                            cmd_obj['playback'] = playback
                            cmd_obj['capture'] = capture
                        except ValueError:
                            print('Ошибка: playback и capture должны быть числами.')
                            cmd_obj = None
                elif action == 'video_get':
                    # без параметров
                    pass
                elif action == 'video_set':
                    if len(parts) < 3:
                        print('video_set: command video_set true|false')
                        cmd_obj = None
                    else:
                        enabled = parts[2].lower() == 'true'
                        cmd_obj['enabled'] = enabled
                elif action == 'call_info':
                    account = parts[2] if len(parts) >= 3 else ''
                    call_id = parts[3] if len(parts) >= 4 else None
                    if account:
                        cmd_obj['account'] = account
                    if call_id:
                        try:
                            cmd_obj['call_id'] = int(call_id)
                        except ValueError:
                            cmd_obj['call_id'] = call_id
                elif action == 'contacts_import':
                    if len(parts) < 3:
                        print('contacts_import: command contacts_import file_path')
                        cmd_obj = None
                    else:
                        cmd_obj['file_path'] = parts[2]
                elif action == 'contacts_export':
                    if len(parts) < 3:
                        print('contacts_export: command contacts_export file_path')
                        cmd_obj = None
                    else:
                        cmd_obj['file_path'] = parts[2]
                elif action == 'chat_send':
                    if len(parts) < 5:
                        print('chat_send: command chat_send account number message')
                        cmd_obj = None
                    else:
                        cmd_obj['account'] = parts[2]
                        cmd_obj['number'] = parts[3]
                        cmd_obj['message'] = ' '.join(parts[4:])
                elif action == 'chat_history':
                    if len(parts) < 4:
                        print('chat_history: command chat_history account number [limit]')
                        cmd_obj = None
                    else:
                        cmd_obj['account'] = parts[2]
                        cmd_obj['number'] = parts[3]
                        if len(parts) >= 5:
                            try:
                                cmd_obj['limit'] = int(parts[4])
                            except ValueError:
                                print('Ошибка: limit должен быть числом.')
                                cmd_obj = None
                # record, hangup, answer, reject, get_accounts, contacts_list, volume_get, video_get - без параметров
            
            if cmd_obj:
                PENDING_COMMANDS.setdefault(CURRENT_TOKEN, []).append(cmd_obj)
                print('Команда добавлена в очередь отправки для токена %r: %s' % (CURRENT_TOKEN, cmd_obj))
            else:
                print('Не удалось создать команду. Используйте: command <idx> или command <action> [args...]')
            continue
        print('Неизвестная команда, help для списка.')


def main():
    # Загрузить конфигурацию при старте
    load_config()
    
    parser = argparse.ArgumentParser(description='TR-069 test server: softphone polls this URL')
    parser.add_argument('--port', type=int, default=9999, help='Port for GET requests')
    parser.add_argument('--account', default='', help='Account name for dnd/autoanswer/select (default: first)')
    parser.add_argument('--call', default='', metavar='NUMBER', help='Number to call via TR-069 (action: call)')
    parser.add_argument('--token', default='', help='Expected X-API-Token from softphone (identifier)')
    args = parser.parse_args()
    account = (args.account or '').strip() or 'default'
    call_number = (args.call or '').strip() or None
    token = (args.token or '').strip()

    # Значения по умолчанию для новых токенов (создаются при первом запросе)
    global DEFAULT_ACCOUNT, DEFAULT_CALL_NUMBER
    DEFAULT_ACCOUNT = account
    DEFAULT_CALL_NUMBER = call_number

    # Если указан явный токен — создаём список доступных команд сразу, чтобы можно было смотреть в CLI
    if token:
        key = token
        AVAILABLE_COMMANDS[key] = build_commands(account, call_number)
    port = args.port
    server = HTTPServer(('127.0.0.1', port), Tr069Handler)
    print('TR-069 test server: http://127.0.0.1:%s/' % port)
    print('Set softphone Active URL to this address and enable Active mode.')
    if token:
        print('Expecting X-API-Token (идентификатор софтфона): %s' % token)
    if call_number:
        print('Call number (куда звонить по action=call): %s' % call_number)
        print('Ответьте на звонок до следующих опросов, чтобы hold/dtmf/mute/record выполнялись во время разговора.')
    if AVAILABLE_COMMANDS:
        for t, cmds in AVAILABLE_COMMANDS.items():
            print('Available commands for token %r: %d' % (t, len(cmds)))
            for i, c in enumerate(cmds):
                print('  %2d: %s' % (i, c))
    else:
        print('Список команд пока пуст. Он будет создан при первом запросе от софтфона.')
    print()
    print('After all commands are consumed, trigger an INCOMING call to test.')
    print('Then answer/reject manually or via passive API (test_passive.py).')
    print('Press Ctrl+C to stop the server. Для управления сервером используйте CLI в этом окне.\n')

    # Запуск CLI в отдельном потоке
    threading.Thread(target=cli_loop, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nServer stopped.')
        server.shutdown()
    sys.exit(0)


if __name__ == '__main__':
    main()
