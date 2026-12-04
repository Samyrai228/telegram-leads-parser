"""Ставит парсер в n8n: credentials, таблица tg_leads, workflow (+ включает его).
Запуск: python3 setup_n8n.py   (ключи берёт из .env, повторный запуск безопасен)"""
import json, pathlib, sys, urllib.request

ROOT = pathlib.Path(__file__).parent
env = dict(l.split('=', 1) for l in (ROOT / '.env').read_text().splitlines() if '=' in l and not l.startswith('#'))
BASE = env.get('N8N_URL', 'http://localhost:5678') + '/api/v1'


def api(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'X-N8N-API-KEY': env['N8N_API_KEY'], 'Content-Type': 'application/json'})
    try:
        return json.load(urllib.request.urlopen(req))
    except urllib.error.HTTPError as e:
        sys.exit(f'{method} {path} -> {e.code}: {e.read().decode()[:500]}')


def credential(name, type_, data):
    # Список credentials через API доступен не во всех версиях: храним id в data/n8n_ids.json
    ids = json.loads(IDS.read_text()) if IDS.exists() else {}
    if name not in ids:
        ids[name] = api('POST', '/credentials', {'name': name, 'type': type_, 'data': data})['id']
        IDS.write_text(json.dumps(ids))
        print('credential создан:', name)
    return ids[name]


IDS = ROOT / 'data' / 'n8n_ids.json'
IDS.parent.mkdir(exist_ok=True)
creds = {
    '__WEBHOOK_CRED__': credential('TG Parser: секрет webhook', 'httpHeaderAuth',
                                   {'name': 'X-Webhook-Secret', 'value': env['WEBHOOK_SECRET']}),
    '__GEMINI_CRED__': credential('TG Parser: ключ Gemini', 'httpHeaderAuth',
                                  {'name': 'x-goog-api-key', 'value': env['GEMINI_API_KEY']}),
    '__TG_CRED__': credential('TG Parser: бот заявок', 'telegramApi', {'accessToken': env['TELEGRAM_BOT_TOKEN']}),
}

COLS = {c: 'string' for c in ['dedup_key', 'chat_title', 'msg_link', 'sender_id', 'sender_username', 'sender_name',
                               'text', 'route_from', 'route_to', 'cargo', 'weight', 'deadline', 'summary',
                               'status', 'card_msg_id', 'also_chats']}  # status и card_msg_id: кнопки карточки и напоминания (bot.py)
COLS.update(unchecked='boolean', urgent='boolean', reminded='boolean')
tables = [t for t in api('GET', '/data-tables?limit=100')['data'] if t['name'] == 'tg_leads']
if not tables:
    tables = [api('POST', '/data-tables', {'name': 'tg_leads', 'columns': [{'name': c, 'type': t} for c, t in COLS.items()]})]
    print('таблица tg_leads создана')
table_id = tables[0]['id']
have = {c['name'] for c in api('GET', f'/data-tables/{table_id}')['columns']}
for c, t in COLS.items():
    if c not in have:  # новые колонки после обновлений workflow
        api('POST', f'/data-tables/{table_id}/columns', {'name': c, 'type': t})
        print('колонка добавлена:', c)

raw = (ROOT / 'workflows' / 'tg-parser.json').read_text()
for k, v in creds.items():
    raw = raw.replace(k, v)
raw = raw.replace('__MODEL__', env.get('GEMINI_MODEL', 'gemini-flash-lite-latest')).replace('__CHAT_ID__', env['MANAGER_CHAT_ID'])
wf = json.loads(raw)
for n in wf['nodes']:
    if n['type'] == 'n8n-nodes-base.dataTable':
        n['parameters']['dataTableId'] = {'__rl': True, 'mode': 'id', 'value': table_id}

body = {k: wf[k] for k in ('name', 'nodes', 'connections', 'settings')}
found = [w for w in api('GET', '/workflows?limit=250')['data'] if w['name'] == wf['name']]
if found:
    wid = found[0]['id']
    api('PUT', f'/workflows/{wid}', body)
else:
    wid = api('POST', '/workflows', body)['id']
api('POST', f'/workflows/{wid}/activate')
print(f'workflow включён: {env.get("N8N_URL", "http://localhost:5678")}/workflow/{wid}')
