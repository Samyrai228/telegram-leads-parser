"""Слушатель ВКонтакте: раз в VK_EVERY секунд читает стены групп из vk_groups.txt и шлёт новые посты
в тот же webhook n8n, что и Telegram (source=vk). Нужен только сервисный ключ приложения VK (бесплатно).
Запуск: python vk.py   (проверка ключа и групп: python vk.py check)"""
import json, os, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone

from tg import post  # тот же POST в n8n с секретом и повторами

TOKEN, STATE = os.environ['VK_TOKEN'], '/data/vk_state.json'
EVERY = int(os.environ.get('VK_EVERY', 300))


def vk(method, **params):
    q = urllib.parse.urlencode({**params, 'access_token': TOKEN, 'v': '5.199'})
    r = json.load(urllib.request.urlopen(f'https://api.vk.com/method/{method}?{q}', timeout=20))
    if 'error' in r:
        raise RuntimeError(f"{method}: {r['error'].get('error_msg')}")
    time.sleep(0.4)  # лимит VK: 3 запроса в секунду
    return r['response']


def groups():
    names = [l.strip().split('/')[-1] for l in open('/app/vk_groups.txt', encoding='utf-8') if l.strip() and not l.startswith('#')]
    out = []
    for i in range(0, len(names), 400):
        res = vk('groups.getById', group_ids=','.join(names[i:i + 400]), fields='members_count')
        out += res['groups'] if isinstance(res, dict) else res
    return [g for g in out if not g.get('is_closed')]  # закрытые группы без вступления не читаются


def cycle(gs, state):
    posts = []
    for g in gs:
        try:
            items = vk('wall.get', owner_id=-g['id'], count=20)['items']
        except RuntimeError as e:
            print(g['screen_name'], e, flush=True)
            continue
        last = state.get(str(g['id']))
        for p in items:
            author = p['from_id'] if p['from_id'] > 0 else p.get('signer_id')  # пост от группы без подписи — реклама/новость
            if last is not None and p['id'] > last and author and p.get('text') and not p.get('is_pinned'):
                posts.append((g, p, author))
        if items:
            state[str(g['id'])] = max([last or 0] + [p['id'] for p in items if not p.get('is_pinned')])
    names = {}
    ids = list({a for _, _, a in posts})
    if ids:
        names = {u['id']: (f"{u['first_name']} {u['last_name']}", u.get('screen_name', '')) for u in
                 vk('users.get', user_ids=','.join(map(str, ids[:1000])), fields='screen_name')}
    for g, p, a in posts:
        name, nick = names.get(a, ('', ''))
        post({'source': 'vk', 'text': p['text'], 'msg_id': p['id'], 'msg_link': f"https://vk.com/wall-{g['id']}_{p['id']}",
              'date': datetime.fromtimestamp(p['date'], timezone.utc).isoformat(), 'chat_id': g['id'], 'chat_title': g['name'],
              'chat_username': g['screen_name'], 'sender_id': a, 'sender_username': nick, 'sender_name': name})
    return len(posts)


if __name__ == '__main__':
    gs = groups()
    print(f'VK: читаю {len(gs)} открытых групп', flush=True)
    if 'check' in sys.argv:
        for g in sorted(gs, key=lambda g: -g.get('members_count', 0)):
            print(g['screen_name'], g.get('members_count'), g['name'])
        sys.exit()
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    first = not state  # первый проход только запоминает последние посты, старое не шлём
    while True:
        n = cycle(gs, state)
        json.dump(state, open(STATE, 'w'))
        if not first:
            print(f'VK: новых постов {n}', flush=True)
        first = False
        time.sleep(EVERY)
