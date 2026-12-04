# -*- coding: utf-8 -*-
"""
Тест passive REST API софтфона.
Запускайте при включённом софтфоне и включённом REST API (passive mode).

Порядок: все GET/POST тесты API, в конце — тест входящего вызова
(нужно инициировать входящий и нажать Enter; скрипт вызовет answer или reject).
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def request(base_url, method, path, body=None, token=None):
    url = base_url.rstrip('/') + path
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header('Content-Type', 'application/json; charset=utf-8')
    if token:
        req.add_header('X-API-Token', token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.getcode(), json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode('utf-8')) if e.read() else {}
    except Exception as e:
        return None, {'error': str(e)}


def get(base_url, path, token=None):
    req = urllib.request.Request(base_url.rstrip('/') + path, method='GET')
    if token:
        req.add_header('X-API-Token', token)
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.getcode(), json.loads(r.read().decode('utf-8'))


def post(base_url, path, data, token=None):
    body = json.dumps(data).encode('utf-8')
    return request(base_url, 'POST', path, body=body, token=token)


def main():
    parser = argparse.ArgumentParser(description='Test passive REST API')
    parser.add_argument('--base', default='http://127.0.0.1:8765', help='API base URL')
    parser.add_argument('--token', default='', help='X-API-Token if required')
    parser.add_argument('--call', default='', metavar='NUMBER', help='Number to call for POST /api/call test (e.g. 1234567890)')
    parser.add_argument('--answer', action='store_true', help='At end: answer incoming (default: reject)')
    args = parser.parse_args()
    base = args.base
    token = args.token or None
    ok_count = 0
    fail_count = 0

    def check(name, code, data, expect_ok=True):
        if expect_ok and code == 200:
            print('  OK:', name)
            return True
        if not expect_ok:
            if code == 200:
                print('  OK:', name)
                return True
            print('  OK (no call):', name)
            return True
        print('  FAIL:', name, '->', code, data)
        return False

    print('=== Passive API tests ===\n')

    # --- GET ---
    print('--- GET ---')
    code, data = get(base, '/api/status', token)
    if not check('GET /api/status', code, data):
        fail_count += 1
        print('  Cannot continue without status. Is softphone running with API on', base, '?')
        sys.exit(1)
    ok_count += 1

    accounts = data.get('accounts', [])
    first_account = (accounts[0]['name'] if accounts else '') or 'default'

    for label, path in [
        ('GET /api/accounts', '/api/accounts'),
        ('GET /api/calls', '/api/calls'),
        ('GET /api/dnd', '/api/dnd?account=' + urllib.parse.quote(first_account)),
        ('GET /api/autoanswer', '/api/autoanswer?account=' + urllib.parse.quote(first_account)),
        ('GET /api/mute', '/api/mute'),
        ('GET /api/mute_speaker', '/api/mute_speaker'),
        ('GET /api/history', '/api/history?limit=10'),
    ]:
        code, data = get(base, path, token)
        if check(label, code, data):
            ok_count += 1
        else:
            fail_count += 1

    # --- POST (config, no call needed) ---
    print('\n--- POST (config) ---')
    for label, path, payload in [
        ('POST /api/dnd off', '/api/dnd', {'account': first_account, 'enabled': False}),
        ('POST /api/dnd on', '/api/dnd', {'account': first_account, 'enabled': True}),
        ('POST /api/dnd off again', '/api/dnd', {'account': first_account, 'enabled': False}),
        ('POST /api/autoanswer off', '/api/autoanswer', {'account': first_account, 'enabled': False}),
        ('POST /api/autoanswer on', '/api/autoanswer', {'account': first_account, 'enabled': True}),
        ('POST /api/autoanswer off again', '/api/autoanswer', {'account': first_account, 'enabled': False}),
    ]:
        code, data = post(base, path, payload, token)
        if check(label, code, data):
            ok_count += 1
        else:
            fail_count += 1

    if len(accounts) >= 2:
        code, data = post(base, '/api/account/select', {'account': accounts[1]['name']}, token)
        if check('POST /api/account/select', code, data):
            ok_count += 1
        else:
            fail_count += 1
        code, data = post(base, '/api/account/select', {'account': first_account}, token)
        if check('POST /api/account/select back', code, data):
            ok_count += 1
        else:
            fail_count += 1

    # --- POST /api/call + hold/dtmf/mute/record с паузами (если указан --call) ---
    pause_sec = 2
    if args.call:
        print('\n--- POST /api/call (куда звонить: %s) ---' % args.call)
        code, data = post(base, '/api/call', {'account': first_account, 'number': args.call}, token)
        if check('POST /api/call', code, data):
            ok_count += 1
        else:
            fail_count += 1
        if code == 200 and data.get('ok'):
            print('  Дождитесь ответа на том телефоне, затем нажмите Enter здесь.')
            try:
                input()
            except EOFError:
                print('  (ожидание 15 сек вместо Enter)')
                time.sleep(15)
            # hold с паузой 10 сек после каждого, затем dtmf, mute_mic, mute_speaker, record
            for label, path, payload, wait_sec in [
                ('POST /api/hold true', '/api/hold', {'hold': True}, 10),
                ('POST /api/hold false', '/api/hold', {'hold': False}, 2),
                ('POST /api/dtmf', '/api/dtmf', {'digits': '1'}, pause_sec),
                ('POST /api/mute (mic mute)', '/api/mute', {'muted': True}, pause_sec),
                ('POST /api/mute (mic unmute)', '/api/mute', {'muted': False}, pause_sec),
                ('POST /api/mute_speaker (speakers mute)', '/api/mute_speaker', {'muted': True}, pause_sec),
                ('POST /api/mute_speaker (speakers unmute)', '/api/mute_speaker', {'muted': False}, pause_sec),
                ('POST /api/record toggle', '/api/record', {}, pause_sec),
            ]:
                code, data = post(base, path, payload, token)
                if check(label, code, data):
                    ok_count += 1
                else:
                    fail_count += 1
                print('  Пауза %s сек...' % wait_sec)
                time.sleep(wait_sec)
            code, data = post(base, '/api/hangup', {}, token)
            if check('POST /api/hangup', code, data):
                ok_count += 1
            else:
                fail_count += 1
    else:
        # Без --call: только проверяем вызовы без активного звонка (ожидаем отказ или ок)
        print('\n--- POST (call-related, без активного звонка) ---')
        for label, path, payload, expect_ok in [
            ('POST /api/hold true', '/api/hold', {'hold': True}, False),
            ('POST /api/hold false', '/api/hold', {'hold': False}, False),
            ('POST /api/dtmf', '/api/dtmf', {'digits': '1'}, False),
            ('POST /api/mute (toggle)', '/api/mute', {}, True),
            ('POST /api/mute_speaker', '/api/mute_speaker', {'muted': True}, False),
            ('POST /api/record toggle', '/api/record', {}, False),
            ('POST /api/transfer', '/api/transfer', {'number': '999'}, False),
            ('POST /api/hangup', '/api/hangup', {}, False),
            ('POST /api/answer (no incoming)', '/api/answer', {}, False),
            ('POST /api/reject (no incoming)', '/api/reject', {}, False),
        ]:
            code, data = post(base, path, payload, token)
            if check(label, code, data, expect_ok=expect_ok):
                ok_count += 1
            else:
                fail_count += 1

    # --- Входящий вызов (в конце) ---
    # События при входящем: incoming_call, call_answered / incoming_missed / incoming_ignored (при закрытии окна без ответа/отказа).
    print('\n--- Входящий вызов (в конце) ---')
    print('Инициируйте входящий вызов на софтфон, дождитесь гудков, затем нажмите Enter здесь.')
    try:
        input()
    except EOFError:
        print('(input skipped)')
    if args.answer:
        code, data = post(base, '/api/answer', {}, token)
        if code == 200 and data.get('ok'):
            print('  OK: POST /api/answer — входящий принят.')
            ok_count += 1
        else:
            print('  FAIL or no incoming: POST /api/answer ->', code, data)
            fail_count += 1
    else:
        code, data = post(base, '/api/reject', {}, token)
        if code == 200 and data.get('ok'):
            print('  OK: POST /api/reject — входящий отклонён.')
            ok_count += 1
        else:
            print('  FAIL or no incoming: POST /api/reject ->', code, data)
            fail_count += 1

    print('\n=== Итого: OK=%s, FAIL=%s ===' % (ok_count, fail_count))
    sys.exit(0 if fail_count == 0 else 1)


if __name__ == '__main__':
    main()
