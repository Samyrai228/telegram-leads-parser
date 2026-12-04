"""Честная оценка чатов после скаута: все сообщения, прошедшие фильтр слов (data/scout_leads.jsonl),
проверяет Gemini по тем же правилам, что и боевой фильтр в n8n (клиент + маршрут Грузия ↔ Россия/Беларусь/Казахстан).
Пишет data/rating.csv, сортировка по настоящим заявкам в неделю. Запуск: python3 rate_chats.py"""
import csv, json, pathlib, sys, time, urllib.request, importlib.util

ROOT = pathlib.Path(__file__).parent
env = dict(l.split('=', 1) for l in (ROOT / '.env').read_text().splitlines() if '=' in l and not l.startswith('#'))
spec = importlib.util.spec_from_file_location('build', ROOT / 'workflows' / 'build.py')
build = importlib.util.module_from_spec(spec); spec.loader.exec_module(build)  # PROMPT боевого фильтра

P = (build.PROMPT.split('from/to:')[0] +  # правила is_client/relevant без полей карточки
     "\nТебе дают JSON-массив сообщений. Ответь JSON-массивом той же длины и порядка: для каждого сообщения true, "
     "если is_client=true и relevant=true и в тексте назван хотя бы один город или страна, иначе false.")
model = env.get('GEMINI_MODEL', 'gemini-flash-lite-latest')


def ask(texts):
    body = {'systemInstruction': {'parts': [{'text': P}]},
            'generationConfig': {'temperature': 0, 'responseMimeType': 'application/json'},
            'contents': [{'role': 'user', 'parts': [{'text': json.dumps(texts, ensure_ascii=False)}]}]}
    for attempt in range(4):
        try:
            req = urllib.request.Request(f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
                                         data=json.dumps(body).encode(),
                                         headers={'x-goog-api-key': env['GEMINI_API_KEY'], 'Content-Type': 'application/json'})
            out = json.loads(json.load(urllib.request.urlopen(req, timeout=90))['candidates'][0]['content']['parts'][0]['text'])
            if len(out) == len(texts):
                return [bool(v) for v in out]
        except Exception as e:
            print('повтор:', e)
        time.sleep(15)
    return [False] * len(texts)  # ponytail: не ответил 4 раза — считаем, что заявок нет


# python3 rate_chats.py data/found_lars.csv — оценить только чаты из этого списка, результат в data/rating_found_lars.csv
only = {r['username'].lower() for r in csv.DictReader(open(sys.argv[1], encoding='utf-8'))} if len(sys.argv) > 1 else None
OUT = ROOT / 'data' / (f'rating_{pathlib.Path(sys.argv[1]).stem}.csv' if only else 'rating.csv')
chats = {}
for line in open(ROOT / 'data' / 'scout_leads.jsonl', encoding='utf-8'):
    c = json.loads(line)
    if only is None or c['username'].lower() in only:
        chats[c['username'].lower()] = c  # последний скаут чата важнее
rows = []
for c in chats.values():
    texts, good = c['texts'], []
    for k in range(0, len(texts), 30):
        verdict = ask(texts[k:k + 30])
        good += [t for t, v in zip(texts[k:k + 30], verdict) if v]
        time.sleep(5)
    week = round(len(good) / c['days'] * 7, 1)
    rows.append([c['username'], c['title'], c['members'], len(texts), week, ' || '.join(t[:150].replace('\n', ' ') for t in good[:4])])
    print(f"{c['username']}: {len(good)}/{len(texts)} настоящих, {week} в неделю", flush=True)
rows.sort(key=lambda r: -r[4])
with open(OUT, 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['username', 'title', 'members', 'filter_hits', 'real_leads_week', 'examples'])
    w.writerows(rows)
print('готово ->', OUT)
