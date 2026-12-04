"""Шлёт тестовые сообщения из tests/messages.json в webhook n8n, как будто их прислал слушатель.
Запуск: python3 tests/send_test.py [с какого номера начать]"""
import json, pathlib, sys, time, urllib.request, datetime

ROOT = pathlib.Path(__file__).parents[1]
env = dict(l.split('=', 1) for l in (ROOT / '.env').read_text().splitlines() if '=' in l and not l.startswith('#'))
run = int(time.time())  # новый id каждый запуск, чтобы дедупликация не съела повтор теста
start = int(sys.argv[1]) if len(sys.argv) > 1 else 0
for i, m in list(enumerate(json.loads((ROOT / 'tests' / 'messages.json').read_text())))[start:]:
    body = {'text': m['text'], 'msg_id': i, 'msg_link': 'https://t.me/durov/1', 'date': datetime.datetime.now().isoformat(),
            'chat_id': 1, 'chat_title': 'ТЕСТ: Русские в Тбилиси', 'chat_username': '',
            'sender_id': run * 100 + i, 'sender_username': '', 'sender_name': f'Тест {i}'}
    req = urllib.request.Request('http://localhost:5678/webhook/tg-parser', data=json.dumps(body).encode(), method='POST',
                                 headers={'Content-Type': 'application/json', 'X-Webhook-Secret': env['WEBHOOK_SECRET']})
    print(urllib.request.urlopen(req).status, m['expect'].ljust(6), m['text'][:50])
    time.sleep(5)  # бесплатный Gemini: не больше ~10 запросов в минуту
