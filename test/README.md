# Тесты REST API софтфона

Перед запуском: включите софтфон и в настройках включите REST API (passive и/или active).

Passive API требует токен: скопируйте его кнопкой **Copy** в Settings → REST API и передайте через `--token`.

## test_passive.py — тест passive API

Проверяет все GET/POST эндпоинты. **В конце** запрашивает входящий вызов: инициируйте звонок на софтфон, дождитесь гудков, нажмите Enter — скрипт отправит answer или reject.

```bash
# из корня проекта
python test/test_passive.py --base http://127.0.0.1:8765

# куда звонить для теста POST /api/call (исходящий)
python test/test_passive.py --call 1234567890

# с токеном
python test/test_passive.py --base http://127.0.0.1:8765 --token YOUR_TOKEN

# в конце принять входящий (answer), по умолчанию — reject
python test/test_passive.py --answer
```

## test_tr069.py — тест TR-069 (active mode)

Запускает HTTP-сервер. Софтфон должен опрашивать этот URL (Active URL в настройках API). Сервер отдаёт команды по одной при каждом опросе. **После отправки всех команд** инициируйте входящий вызов и примите/отклоните вручную или через passive API.

```bash
# сервер на порту 9999
python test/test_tr069.py --port 9999

# куда звонить: добавить команду call с указанным номером (и затем hangup)
python test/test_tr069.py --call 1234567890

# имя аккаунта для команд dnd/autoanswer/account_select/call
python test/test_tr069.py --account my_account
```

В настройках софтфона: REST API → Active mode → URL = `http://127.0.0.1:9999/`, интервал опроса например 2–5 сек.

События, которые софтфон шлёт на active URL (POST): `incoming_call`, `incoming_ignored` (закрытие окна входящего без ответа/отказа), `incoming_rejected`, `incoming_missed`, `call_answered`, `outgoing_call`, `call_ended`, `dnd_changed`, `autoanswer_changed`, `presence_changed`, и др. — см. rest_api.py. В CLI тестового сервера команда **events [N]** выводит последние N полученных событий (по умолчанию 20) — удобно проверить приход `incoming_ignored` после игнора входящего.
