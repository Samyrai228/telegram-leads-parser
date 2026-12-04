"""Бот заявок: кнопки статуса на карточке, напоминания и /start.

- Кнопки «Взял / Не заявка / Клиент / Сделка» на карточке → статус в таблице tg_leads (n8n), галочка на нажатой кнопке.
  «Не заявка» попадает в примеры для Gemini (workflow берёт последние 15).
- Карточку не взяли за 10 минут → одно напоминание ответом на карточку.
- /start в личке боту → бот присылает chat id (так подключаем менеджера: MANAGER_CHAT_ID в .env).
- Каждый день в 21:00 (Тбилиси) — сводка за сутки; по воскресеньям в 20:00 — проверка пропущенных заявок.
Бот получает обновления сам (getUpdates), ngrok и webhook не нужны. Запуск: docker compose up -d bot
"""
import html, json, os, random, time, urllib.parse, urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone

TOKEN, MANAGER = os.environ['TELEGRAM_BOT_TOKEN'], os.environ.get('MANAGER_CHAT_ID', '')
N8N = os.environ.get('N8N_URL', 'http://host.docker.internal:5678') + '/api/v1'
OFFSET, SCHEDULE = '/data/bot_offset', '/data/bot_schedule.json'
REPORT = os.environ.get('ALERT_CHAT_ID') or MANAGER  # сводки и проверка пропусков — владельцу
WORKFLOW = os.environ.get('N8N_WORKFLOW_ID', 'irF8F5aPFND06i8b')
GEMINI_MODEL = os.environ.get('GEMINI_MODEL', 'gemini-flash-lite-latest')
TBILISI = timezone(timedelta(hours=4))
STATUS = {'taken': 'взял', 'junk': 'не заявка', 'client': 'клиент', 'deal': 'сделка'}
REMIND_AFTER, REMIND_WINDOW = timedelta(minutes=10), timedelta(hours=3)


def tg(method, **params):
    req = urllib.request.Request(f'https://api.telegram.org/bot{TOKEN}/{method}', data=json.dumps(params).encode(),
                                 headers={'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=70))['result']


def n8n(method, path, body=None):
    req = urllib.request.Request(N8N + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'X-N8N-API-KEY': os.environ['N8N_API_KEY'], 'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=30))


def table_id():
    while True:  # после включения Mac n8n поднимается позже бота — ждём
        try:
            return next(t['id'] for t in n8n('GET', '/data-tables?limit=100')['data'] if t['name'] == 'tg_leads')
        except Exception as e:
            print('n8n ещё не готов:', type(e).__name__, flush=True)
            time.sleep(15)


def update_row(table, row_id, data):
    n8n('PATCH', f'/data-tables/{table}/rows/update',
        {'filter': {'type': 'and', 'filters': [{'columnName': 'id', 'condition': 'eq', 'value': row_id}]}, 'data': data})


def on_callback(table, q):
    try:
        _, status, row_id = q['data'].split(':')
        update_row(table, int(row_id), {'status': status})
    except Exception as e:
        print('статус не записан:', e, flush=True)
        return tg('answerCallbackQuery', callback_query_id=q['id'], text='Не получилось, попробуйте ещё раз')
    tg('answerCallbackQuery', callback_query_id=q['id'], text=f'Статус: {STATUS.get(status, status)}')
    kb = q['message'].get('reply_markup', {}).get('inline_keyboard', [])
    for row in kb:  # галочка только на нажатой кнопке статуса
        for b in row:
            if 'callback_data' in b:
                b['text'] = ('✅ ' if b['callback_data'] == q['data'] else '') + b['text'].removeprefix('✅ ')
    try:
        tg('editMessageReplyMarkup', chat_id=q['message']['chat']['id'], message_id=q['message']['message_id'],
           reply_markup={'inline_keyboard': kb})
    except Exception as e:  # «message is not modified» при повторном нажатии — не страшно
        print('кнопки не обновлены:', e, flush=True)


def on_message(m):
    if m.get('chat', {}).get('type') == 'private' and m.get('text', '').startswith('/start'):
        tg('sendMessage', chat_id=m['chat']['id'],
           text=f"Здравствуйте! Сюда будут приходить заявки на доставку.\nВаш chat id: {m['chat']['id']} — "
                'передайте его тому, кто настраивает бота.')
        print(f"/start от {m['chat'].get('first_name', '')} chat id {m['chat']['id']}", flush=True)


def remind(table):
    """Карточки без статуса старше 10 минут (но не старше 3 часов) — одно напоминание."""
    now = datetime.now(timezone.utc)
    f = {'type': 'and', 'filters': [{'columnName': 'createdAt', 'condition': 'gt', 'value': (now - REMIND_WINDOW).isoformat()}]}
    rows = n8n('GET', f'/data-tables/{table}/rows?limit=100&filter=' + urllib.parse.quote(json.dumps(f)))['data']
    for r in rows:
        created = datetime.fromisoformat(r['createdAt'].replace('Z', '+00:00'))
        if r.get('status') or r.get('reminded') or not r.get('card_msg_id') or now - created < REMIND_AFTER:
            continue
        mins = int((now - created).total_seconds() // 60)
        try:
            tg('sendMessage', chat_id=MANAGER, reply_to_message_id=int(r['card_msg_id']), allow_sending_without_reply=True,
               text=f'⏰ Заявка ждёт {mins} мин. Человек может найти попутчика — напишите ему сейчас '
                    'или отметьте «Не заявка».')
        except Exception as e:
            print('напоминание не ушло:', e, flush=True)
        update_row(table, r['id'], {'reminded': True})  # ponytail: одно напоминание на заявку


def rows_since(table, since):
    f = {'type': 'and', 'filters': [{'columnName': 'createdAt', 'condition': 'gt', 'value': since.isoformat()}]}
    out, cursor = [], ''
    while True:
        r = n8n('GET', f'/data-tables/{table}/rows?limit=250&filter=' + urllib.parse.quote(json.dumps(f)) +
                (f'&cursor={cursor}' if cursor else ''))
        out += r['data']
        cursor = r.get('nextCursor')
        if not cursor:
            return [x for x in out if not (x.get('chat_title') or '').startswith('ТЕСТ')]


def daily_report(table):
    """Сводка за сутки: сколько заявок, что с ними сделали, какие чаты дали больше всего."""
    rows = rows_since(table, datetime.now(timezone.utc) - timedelta(days=1))
    st = Counter(r.get('status') or 'none' for r in rows)
    chats = Counter(r['chat_title'] for r in rows).most_common(5)
    text = '\n'.join([
        f'📊 <b>Заявки за сутки: {len(rows)}</b>',
        f'✋ взяли: {st["taken"] + st["client"] + st["deal"]}   👤 клиенты: {st["client"] + st["deal"]}   💰 сделки: {st["deal"]}',
        f'🚫 не заявка: {st["junk"]}   ⏳ без ответа: {st["none"]}',
        f'🔁 писали в несколько чатов: {sum(1 for r in rows if r.get("also_chats"))}',
        '', '<b>Чаты:</b>', *[f'• {html.escape(c)} — {n}' for c, n in chats]] if rows else ['📊 За сутки заявок не было.'])
    tg('sendMessage', chat_id=REPORT, text=text, parse_mode='HTML')


MISS_PROMPT = (
    'Тебе дают JSON-массив сообщений из Telegram-чатов. Для каждого ответь true, если автор САМ хочет отправить или передать '
    'посылку, документы, вещи или груз (ищет попутчика, курьера, перевозчика или спрашивает, как отправить), и один конец '
    'маршрута в Грузии, а другой в России, Беларуси или Казахстане (или второй не назван). Реклама перевозчиков, пассажиры, '
    'вакансии, грузчики, доставка по городу — false. Ответь JSON-массивом true/false той же длины.')


def weekly_misses():
    """Раз в неделю: ~200 сообщений, которые фильтр слов отбросил, проверяет Gemini — нашлись ли пропущенные заявки."""
    texts, cursor, week = [], '', datetime.now(timezone.utc) - timedelta(days=7)
    while len(texts) < 3000:
        r = n8n('GET', '/executions?workflowId=' + WORKFLOW + '&includeData=true&limit=100' + (f'&cursor={cursor}' if cursor else ''))
        for e in r['data']:
            rd = e['data']['resultData']['runData']
            if 'Фильтр 1: ключевые слова' in rd and not rd['Фильтр 1: ключевые слова'][0]['data']['main'][0]:
                t = rd['Сообщение из Telegram'][0]['data']['main'][0][0]['json']['body'].get('text', '')
                if 25 <= len(t) <= 600:
                    texts.append(t)
        cursor = r.get('nextCursor')
        if not cursor or datetime.fromisoformat(r['data'][-1]['startedAt'].replace('Z', '+00:00')) < week:
            break
    sample = random.sample(texts, min(200, len(texts)))
    found = []
    for k in range(0, len(sample), 40):
        part = sample[k:k + 40]
        body = {'systemInstruction': {'parts': [{'text': MISS_PROMPT}]},
                'generationConfig': {'temperature': 0, 'responseMimeType': 'application/json'},
                'contents': [{'role': 'user', 'parts': [{'text': json.dumps(part, ensure_ascii=False)}]}]}
        req = urllib.request.Request(f'https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent',
                                     data=json.dumps(body).encode(),
                                     headers={'x-goog-api-key': os.environ['GEMINI_API_KEY'], 'Content-Type': 'application/json'})
        try:
            v = json.loads(json.load(urllib.request.urlopen(req, timeout=90))['candidates'][0]['content']['parts'][0]['text'])
            found += [t for t, ok in zip(part, v) if ok]
        except Exception as e:
            print('проверка пропусков:', e, flush=True)
        time.sleep(10)
    with open('/data/misses.txt', 'a', encoding='utf-8') as f:  # отсюда дополняем filters/keywords.json
        f.writelines(f'{datetime.now():%Y-%m-%d}\t{t.replace(chr(10), " ")}\n' for t in found)
    tg('sendMessage', chat_id=REPORT, parse_mode='HTML', text=(
        f'🔎 <b>Проверка пропусков за неделю</b>: из {len(sample)} отброшенных фильтром сообщений ИИ считает заявками {len(found)}.\n'
        + '\n'.join(f'• {html.escape(t[:200])}' for t in found[:10])
        + ('\nСписок в data/misses.txt — по нему дополняем слова фильтра.' if found else '')))


def scheduled(table, state):
    """Сводка каждый день в 21:00, проверка пропусков по воскресеньям (время Тбилиси)."""
    now = datetime.now(TBILISI)
    if now.hour >= 21 and state.get('report') != str(now.date()):
        state['report'] = str(now.date())
        daily_report(table)
    if now.weekday() == 6 and now.hour >= 20 and state.get('misses') != str(now.date()):
        state['misses'] = str(now.date())
        weekly_misses()
    json.dump(state, open(SCHEDULE, 'w'))


def main():
    table, offset, last_remind = table_id(), int(open(OFFSET).read()) if os.path.exists(OFFSET) else 0, 0
    state = json.load(open(SCHEDULE)) if os.path.exists(SCHEDULE) else {}
    print('Бот слушает кнопки', flush=True)
    while True:
        try:
            for u in tg('getUpdates', offset=offset, timeout=50, allowed_updates=['message', 'callback_query']):
                offset = u['update_id'] + 1
                if 'callback_query' in u and u['callback_query'].get('data', '').startswith('st:'):
                    on_callback(table, u['callback_query'])
                elif 'message' in u:
                    on_message(u['message'])
                open(OFFSET, 'w').write(str(offset))
            if MANAGER and time.time() - last_remind > 60:
                remind(table)
                last_remind = time.time()
                if REPORT:
                    scheduled(table, state)
        except Exception as e:  # нет интернета, n8n перезапускается — ждём и пробуем снова
            print('ошибка:', type(e).__name__, e, flush=True)
            time.sleep(15)


if __name__ == '__main__':
    main()
