"""Слушатель Telegram для парсера заявок.

Команды:
  python tg.py login   — один раз войти во второй аккаунт (спросит телефон и код)
  python tg.py listen  — слушать чаты, слать сообщения в n8n, понемногу вступать в чаты из chats.txt
  python tg.py find    — поискать публичные группы по запросам, сохранить в /data/found.csv
  python tg.py scout [файл] — оценить группы: сообщений в день, заявок в неделю, % рекламы -> /data/scout.csv

Аккаунт только читает: ничего не пишет в чаты.
"""
import asyncio, csv, json, os, random, re, sys, time, urllib.request, zlib

from telethon import TelegramClient, events, errors, functions, types

DATA = '/data'
client = None  # создаётся в main(): Telethon привязан к event loop
# Несколько читающих аккаунтов: у каждого своя сессия и своя половина чатов (ACCOUNT=1..ACCOUNTS)
ACCOUNT, ACCOUNTS = int(os.environ.get('ACCOUNT', 1)), int(os.environ.get('ACCOUNTS', 1))
SUFFIX = '' if ACCOUNT == 1 else str(ACCOUNT)
JOINED = f'{DATA}/joined{SUFFIX}.txt'  # строки "чат<TAB>статус" — что уже пробовали
JOIN_PER_DAY = int(os.environ.get('JOIN_PER_DAY', 12))


def post(payload):
    req = urllib.request.Request(os.environ['N8N_WEBHOOK_URL'], data=json.dumps(payload).encode(), method='POST',
                                 headers={'Content-Type': 'application/json', 'X-Webhook-Secret': os.environ['WEBHOOK_SECRET']})
    for attempt in range(3):
        try:
            urllib.request.urlopen(req, timeout=15).read()
            return
        except Exception as e:
            print('n8n недоступен:', e, flush=True)
            time.sleep(5 * (attempt + 1))
    # ponytail: после 3 попыток сообщение теряется; очередь на диске, если n8n будет часто падать


async def on_message(event):
    msg = event.message
    if not event.is_group or not msg.message or len(msg.message) < 15:
        return
    chat = await event.get_chat()
    if not getattr(chat, 'megagroup', False) or (chat.username or '').lower() in MUTED:
        return  # маленькие обычные группы: на сообщения в них нельзя дать ссылку
    await forward(chat, msg)


async def forward(chat, msg):
    """Отправить сообщение группы в n8n (общий путь для вступивших чатов и чтения без вступления)."""
    sender = await msg.get_sender()
    if sender is None or getattr(sender, 'bot', False):
        return
    link = f'https://t.me/{chat.username}/{msg.id}' if chat.username else f'https://t.me/c/{chat.id}/{msg.id}'
    name = ' '.join(filter(None, [getattr(sender, 'first_name', None), getattr(sender, 'last_name', None)])) \
        or getattr(sender, 'title', '')
    r = msg.reply_to  # в форумах сообщение в теме тоже reply_to, но без reply_to_top_id
    is_reply = bool(r and r.reply_to_msg_id and (not r.forum_topic or r.reply_to_top_id))
    await asyncio.to_thread(post, {
        'text': msg.message, 'msg_id': msg.id, 'msg_link': link, 'date': msg.date.isoformat(),
        'chat_id': chat.id, 'chat_title': chat.title, 'chat_username': chat.username or '',
        'sender_id': sender.id, 'sender_username': getattr(sender, 'username', None) or '', 'sender_name': name,
        'is_reply': is_reply,
    })


def read_joined():
    if not os.path.exists(JOINED):
        return {}
    return dict(line.rstrip('\n').split('\t', 1) for line in open(JOINED, encoding='utf-8') if '\t' in line)


def chat_list(path, muted=False):
    """Строки файла чатов без комментариев (# в начале или после ссылки).
    Строка с «-» в начале — чат выключен: в него не вступаем и его сообщения не шлём (muted=True вернёт такие)."""
    lines = [c for c in (l.split('#')[0].strip() for l in open(path, encoding='utf-8')) if c]
    return [c[1:].strip() for c in lines if c.startswith('-')] if muted else [c for c in lines if not c.startswith('-')]


MUTED = {c.removeprefix('https://').removeprefix('t.me/').removeprefix('@').lower() for c in chat_list('/app/chats.txt', muted=True)} \
    if os.path.exists('/app/chats.txt') else set()
ALIVE = f'{DATA}/alive{SUFFIX}'
WATCH_STATE = f'{DATA}/watch_state{SUFFIX}.json'  # чат -> id последнего прочитанного сообщения
GEO_RE = re.compile(r'грузи[яюи]|тбилис|батум|кутаис|ларс|владикав|georgia|tbilisi|batumi')
GEO_TITLE = re.compile(GEO_RE.pattern + r'|🇬🇪|кобулет|рустав|гудаур|клумба')  # чат про Грузию: из него берём всё, что прошло фильтр


async def watcher():
    """Читает открытые чаты из watch.txt без вступления: раз в ~15 минут каждый, новые сообщения шлёт в n8n.
    Чтобы не грузить n8n и Gemini, шлём только то, что прошло фильтр слов, а в чатах не про Грузию —
    ещё и с Грузией в тексте (иначе маршрут не наш)."""
    if not os.path.exists('/app/watch.txt'):
        return
    check = lead_filter()
    names = [c.split('/')[-1].lstrip('@') for c in chat_list('/app/watch.txt')
             if zlib.crc32(c.lower().encode()) % ACCOUNTS == ACCOUNT - 1]
    state = json.load(open(WATCH_STATE)) if os.path.exists(WATCH_STATE) else {}
    ents, dead = {}, set()
    print(f'читаю без вступления {len(names)} чатов', flush=True)
    while True:
        for u in names:
            if u in dead:
                continue
            try:
                if u not in ents:
                    ent, note = await resolve_group(u)  # у канала берём его обсуждение; имя запоминается в сессии
                    if isinstance(ent, str):
                        dead.add(u)
                        print(f'{u}: {note}, пропускаю', flush=True)
                        continue
                    ents[u] = ent
                ent = ents[u]
                if not getattr(ent, 'left', True):
                    continue  # уже вступили — сообщения и так приходят
                msgs = [m async for m in client.iter_messages(ent, min_id=state.get(u, 0), limit=100)]
                if u in state:
                    geo = bool(GEO_TITLE.search(ent.title.lower()))
                    for m in reversed(msgs):
                        t = (m.message or '').lower().replace('ё', 'е')
                        if len(t) >= 15 and check(t)[0] and (geo or GEO_RE.search(t)):
                            await forward(ent, m)
                if msgs:
                    state[u] = max(m.id for m in msgs)  # первый проход только запоминает, старое не шлём
                    json.dump(state, open(WATCH_STATE, 'w'))
            except errors.FloodWaitError as e:
                print(f'Telegram просит подождать {e.seconds} c, чтение на паузе', flush=True)
                await asyncio.sleep(e.seconds + 30)
            except (ValueError, errors.RPCError) as e:  # нет такого чата, закрыт, читать можно только участникам
                dead.add(u)
                print(f'{u}: {type(e).__name__}, пропускаю', flush=True)
            except Exception as e:  # сеть: попробуем на следующем круге
                print(f'{u}: {type(e).__name__}: {e}', flush=True)
            await asyncio.sleep(max(900 / max(len(names), 1), 20) * random.uniform(0.8, 1.2))


async def watchdog():
    """Раз в минуту отмечает, что связь с Telegram есть. Если перерыв был дольше 30 минут
    (нет интернета/VPN, Mac спал) — после восстановления пишет в бот, когда не работали."""
    while True:
        if client.is_connected():
            now = time.time()
            last = float(open(ALIVE).read() or now) if os.path.exists(ALIVE) else now
            if now - last > 1800:
                fmt = lambda t: time.strftime('%d.%m %H:%M', time.gmtime(t + 4 * 3600))  # Тбилиси, UTC+4
                await asyncio.to_thread(alert, f'⚠️ Слушатель {ACCOUNT} не работал с {fmt(last)} до {fmt(now)} (Тбилиси): '
                                               'не было связи с Telegram или Mac спал. Пропущенное дочитываю.')
            open(ALIVE, 'w').write(str(now))
        await asyncio.sleep(60)


def alert(text):
    token, chat = os.environ.get('TELEGRAM_BOT_TOKEN'), os.environ.get('ALERT_CHAT_ID')
    if not (token and chat):
        return
    try:
        urllib.request.urlopen(urllib.request.Request(f'https://api.telegram.org/bot{token}/sendMessage',
                                   data=json.dumps({'chat_id': chat, 'text': text}).encode(),
                                   headers={'Content-Type': 'application/json'}), timeout=15)
    except Exception as e:
        print('предупреждение не ушло:', e, flush=True)


async def resolve_group(ref):
    """Группа, которую можно читать: сама группа, обсуждение канала или закрытый чат, где мы уже состоим.
    Возвращает (entity, пометка) или ('название<TAB>участники', причина), если читать нельзя."""
    if ref.startswith('+'):
        inv = await client(functions.messages.CheckChatInviteRequest(ref[1:]))
        if isinstance(inv, types.ChatInviteAlready):
            return inv.chat, 'закрытый'
        return f'{inv.title}\t{inv.participants_count}', 'закрытый: вступить, чтобы оценить'
    ent = await client.get_entity(ref)
    if getattr(ent, 'broadcast', False):
        full = await client(functions.channels.GetFullChannelRequest(ent))
        linked = full.full_chat.linked_chat_id
        chat = next((c for c in full.chats if c.id == linked), None)
        if chat is None:
            return f'{ent.title}\t{full.full_chat.participants_count}', 'канал без обсуждения'
        return chat, f'обсуждение канала {ent.title}'
    if not getattr(ent, 'megagroup', False):
        return f'{getattr(ent, "title", "")}\t', 'не группа'
    return ent, ''


async def join_one(ref):
    """Вступить в чат по @username, t.me/username или t.me/+инвайт. Возвращает статус."""
    ref = ref.strip().removeprefix('https://').removeprefix('http://').removeprefix('t.me/').removeprefix('@')
    try:
        if ref.startswith('+') or ref.startswith('joinchat/'):
            await client(functions.messages.ImportChatInviteRequest(ref.split('/')[-1].lstrip('+')))
            return 'joined'
        ent, note = await resolve_group(ref)
        if isinstance(ent, str):
            return f'skip:{note}'  # канал без обсуждения — клиенты там не пишут
        await client(functions.channels.JoinChannelRequest(ent))  # у канала вступаем в его обсуждение
        return 'joined' + (f' ({note})' if note else '')
    except errors.FloodWaitError:
        raise
    except errors.UserAlreadyParticipantError:
        return 'joined'
    except Exception as e:
        return f'error:{type(e).__name__}'


async def joiner():
    """Вступает в новые чаты из chats.txt равномерно, JOIN_PER_DAY штук в сутки."""
    while True:
        # пауза считается от последнего вступления (время файла), чтобы перезапуски не давали лишних вступлений
        if os.path.exists(JOINED):
            await asyncio.sleep(max(0, os.path.getmtime(JOINED) + 86400 / JOIN_PER_DAY * 0.7 - time.time()))
        done = read_joined()
        todo = [c for c in chat_list('/app/chats.txt') if c not in done
                and zlib.crc32(c.lower().encode()) % ACCOUNTS == ACCOUNT - 1]  # чат достаётся одному аккаунту
        if todo:
            try:
                status = await join_one(todo[0])
            except errors.FloodWaitError as e:
                print(f'Telegram просит подождать {e.seconds} c, вступления на паузе', flush=True)
                await asyncio.sleep(e.seconds + 60)
                continue
            if status in ('error:ConnectionError', 'error:OSError', 'error:TimeoutError'):
                print(f'вступление {todo[0]}: нет связи, попробую позже', flush=True)  # не записываем — повторим
                await asyncio.sleep(600)
                continue
            with open(JOINED, 'a', encoding='utf-8') as f:
                f.write(f'{todo[0]}\t{status}\n')
            print(f'вступление {todo[0]}: {status} (осталось {len(todo) - 1})', flush=True)
        # случайная пауза вокруг 24ч/JOIN_PER_DAY, чтобы не выглядеть как бот
        await asyncio.sleep(86400 / JOIN_PER_DAY * random.uniform(0.7, 1.3))


RU = ['москва', 'мск', 'подмосковье', 'питер', 'спб', 'новосибирск', 'екатеринбург', 'казань', 'краснодар', 'сочи',
      'ростов', 'нижний новгород', 'самара', 'уфа', 'челябинск', 'пермь', 'воронеж', 'владикавказ', 'минск', 'алматы']
GE = ['тбилиси', 'батуми', 'кутаиси', 'грузия']
QUERIES = ([f'{c} {t}' for c in RU for t in ['чат', 'общение', 'мамы', 'барахолка', 'знакомства', 'работа', 'грузины']] +
           [f'{c} {t}' for c in GE for t in ['чат', 'русские', 'релоканты', 'мамы', 'барахолка', 'работа', 'знакомства',
                                             'афиша', 'общение', 'it', 'бизнес', 'аренда', 'переезд', 'женский']] +
           ['грузины в москве', 'грузинская диаспора', 'грузины россии', 'кавказ чат', 'мигранты москва', 'эмигранты чат',
            'уехавшие', 'релоканты', 'путешествия грузия', 'грузия туризм', 'отдых в грузии', 'авиабилеты грузия',
            'попутчики грузия', 'попутчики россия грузия', 'посылки попутчики', 'передать посылку', 'оказия',
            'верхний ларс', 'граница грузии', 'владикавказ тбилиси', 'гудаури', 'казбеги'])
# Вторая волна: python tg.py find extra
EXTRA = ([f'{c} {t}' for c in ['химки', 'зеленоград', 'мытищи', 'люберцы', 'балашиха', 'одинцово', 'красногорск', 'подольск',
                                'королев', 'реутов', 'бутово', 'новая москва', 'коммунарка', 'девяткино', 'мурино', 'кудрово',
                                'пушкин', 'колпино', 'тверь', 'тула', 'ярославль', 'калининград', 'ставрополь', 'пятигорск',
                                'минеральные воды', 'нальчик', 'грозный', 'махачкала', 'тюмень', 'красноярск', 'омск', 'иркутск']
          for t in ['чат', 'соседи']] +
         ['осетия чат', 'северная осетия', 'кавказцы', 'грузины спб', 'грузины питер', 'грузинский', 'сакартвело',
          'русские за границей', 'эмиграция чат', 'переезд за границу', 'экспаты', 'зимовка', 'digital nomads',
          'армения грузия', 'ереван тбилиси', 'туристы грузия', 'вино грузия', 'горнолыжка', 'аэропорт тбилиси',
          'кутаиси аэропорт', 'рейсы тбилиси', 'авиабилеты москва', 'дешевые билеты', 'пересадки', 'ларс', 'попутчики владикавказ',
          'попутчики москва', 'попутчики спб', 'передачки', 'посылки', 'blablacar',
          'краснодар грузия', 'краснодар батуми', 'краснодар тбилиси', 'краснодар переезд', 'краснодар соседи',
          'краснодар жк', 'краснодар район', 'краснодар афиша', 'кубань чат', 'кубань общение', 'новороссийск чат',
          'анапа чат', 'геленджик чат', 'армавир чат', 'адлер чат', 'сочи соседи', 'туапсе чат', 'майкоп чат',
          'краснодар попутчики', 'попутчики краснодар батуми', 'юг россии чат',
          # скаут показал: больше всего клиентов в чатах «посылки и попутчики»
          'посылки попутчики', 'попутчики посылки', 'передать посылку попутчик', 'посылки доставки попутчики',
          'попутчики минск москва', 'попутчики москва минск', 'попутчики ереван', 'попутчики армения россия',
          'попутчики казахстан россия', 'попутчики алматы москва', 'попутчики турция россия', 'попутчики стамбул',
          'посылки из россии', 'посылки в россию', 'передачи попутчики', 'кто летит чат', 'летит кто',
          'перевозки посылки попутчики', 'попутчики грузия', 'попутчики батуми', 'попутчики тбилиси москва',
          'путешественники грузия', 'bazaar тбилиси', 'bazaar батуми', 'грузия чат bazaar',
          # комьюнити, где спрашивают советы (просьба пользователя 21.11)
          'клумба', 'клумба чат', 'ковчег', 'взаимопомощь', 'справочная москва', 'спросить совет', 'комьюнити москва',
          'сообщество москва', 'random coffee', 'нетворкинг москва', 'экспаты москва', 'иностранцы в москве',
          'грузинская община', 'осетины москва', 'беларусы в грузии', 'беларусы москва', 'wildberries грузия',
          'озон грузия', 'выкуп россия грузия', 'посылки перевозчики', 'кто куда', 'travelask'])
# Третья волна — комьюнити по интересам, где люди советуются: python tg.py find community
COMMUNITY = ([f'{t} {c}' for c in ['москва', 'мск', 'спб', 'питер', 'тбилиси', 'батуми', 'грузия']
              for t in ['вело', 'велосипед', 'бег', 'бегуны', 'походы', 'горы', 'альпинизм', 'скалолазание', 'йога',
                        'сноуборд', 'лыжи', 'серфинг', 'дайвинг', 'фото', 'фотографы', 'мото', 'авто клуб', 'туристы',
                        'путешествия', 'автостоп', 'нетворкинг', 'предприниматели', 'стартапы', 'it', 'дизайнеры',
                        'маркетологи', 'продакты', 'психологи', 'творческие', 'музыканты', 'танцы', 'настолки',
                        'книжный клуб', 'волонтеры', 'собачники', 'кошатники', 'родители', 'зож', 'вегетарианцы', 'винный клуб']] +
             ['digital nomads', 'номады', 'цифровые кочевники', 'путешественники чат', 'travel chat', 'тревел чат',
              'клуб путешественников', 'бэкпекеры', 'каучсерфинг', 'горный клуб', 'турклуб', 'хайкинг', 'трекинг'])
# IT-работа (личный список, каналы тоже берём): python tg.py find it
IT = ([f'{t} {c}' for c in ['москва', 'спб', 'питер', 'россия', 'казань', 'новосибирск', 'екатеринбург', 'нижний новгород',
                             'краснодар', 'минск', 'ереван', 'армения', 'алматы', 'казахстан', 'тбилиси', 'сербия', 'кипр',
                             'черногория', 'турция', 'дубай']
       for t in ['it', 'айтишники', 'it вакансии', 'it нетворкинг', 'программисты', 'разработчики']] +
      [f'{t} {k}' for t in ['вакансии', 'работа', 'jobs', 'резюме'] for k in
       ['python', 'frontend', 'backend', 'javascript', 'react', 'java', 'golang', 'php', 'devops', 'qa', 'тестировщик',
        'аналитик', 'data science', 'ml', '1с', 'ios', 'android', 'flutter', 'c#', 'product manager', 'дизайнер ux',
        'project manager', 'системный администратор', 'n8n', 'no-code', 'ai', 'автоматизация']] +
      ['удаленка it', 'удаленная работа it', 'it фриланс', 'фриланс разработчики', 'заказы разработка', 'it стартапы',
       'ищу разработчика', 'ищу программиста', 'it рекрутеры', 'it hr', 'it релокация', 'it джуниор', 'стажировки it',
       'it карьера', 'it комьюнити', 'tech chat', 'it чат', 'айти чат', 'it сходки', 'it митапы'])
# Четвёртая волна (04.12): то, что реально конвертит — Ларс/Владикавказ, переезды (крупный груз), диаспора, карго, бизнес.
# Каналы тоже берём: скаут читает их обсуждение. python tg.py find lars (с MIN_MEMBERS=1000)
LARS = ['верхний ларс', 'ларс очередь', 'ларс граница', 'кпп ларс', 'дариали', 'казбеги', 'степанцминда',
        'военно-грузинская дорога', 'владикавказ', 'владикавказ чат', 'владикавказ тбилиси', 'такси владикавказ тбилиси',
        'трансфер тбилиси владикавказ', 'попутчики владикавказ тбилиси', 'граница россия грузия', 'въезд в грузию',
        'переезд в грузию', 'переезд в батуми', 'переезд в тбилиси', 'релокация грузия', 'жизнь в грузии', 'грузия эмиграция',
        'русские в батуми', 'русские в тбилиси', 'грузины в спб', 'грузины краснодар', 'грузины ростов', 'грузины сочи',
        'грузинская община москва', 'груз россия грузия', 'грузоперевозки грузия', 'доставка грузия', 'посылки грузия',
        'посылки тбилиси', 'посылки батуми', 'карго грузия', 'сдэк грузия', 'beezon', 'авто из грузии', 'растаможка грузия',
        'пригон авто грузия', 'поти', 'вэд грузия', 'импорт грузия', 'бизнес в грузии', 'селлеры wildberries', 'ozon селлеры',
        'кутаиси', 'кобулети', 'гудаури чат', 'зугдиди', 'рустави']
# Пятая волна (04.12): «тусовки» Москвы и Питера, где спрашивают советы. python tg.py find city (MIN_MEMBERS=2000)
CITY = [f'{t} {c}' for c in ['москва', 'мск', 'спб', 'питер'] for t in [
    'болталка', 'чат общение', 'взаимопомощь', 'советы', 'подслушано', 'отдам даром', 'женский чат', 'девочки',
    'мамы', 'родители', 'соседи', 'жк', 'район', 'студенты', 'релоканты', 'вернувшиеся', 'путешественники', 'туристы',
    'собачники', 'кошатники', 'бег', 'йога', 'настолки', 'книжный клуб', 'английский клуб', 'кино клуб', 'волонтеры']] + [
    'юао чат', 'сао чат', 'свао чат', 'вао чат', 'зао чат', 'юзао чат', 'цао чат', 'сзао чат', 'ювао чат',
    'василеостровский чат', 'приморский район чат', 'невский район чат', 'московский район спб', 'выборгский район чат',
    'красногвардейский чат', 'купчино чат', 'парнас чат', 'шушары чат', 'новая москва чат', 'химки соседи', 'мытищи соседи']
MIN_MEMBERS = int(os.environ.get('MIN_MEMBERS', 5000))


async def find():
    """Ищет публичные группы по QUERIES, пишет /data/found.csv (только >= MIN_MEMBERS участников)."""
    seen = {}
    wave = next((w for w in ('extra', 'community', 'it', 'lars', 'city') if w in sys.argv), '')
    queries = {'extra': EXTRA, 'community': COMMUNITY, 'it': IT, 'lars': LARS, 'city': CITY}.get(wave, QUERIES)
    out = f'{DATA}/found_{wave}.csv' if wave else f'{DATA}/found.csv'
    for i, q in enumerate(queries):
        try:
            res = await client(functions.contacts.SearchRequest(q=q, limit=50))
        except errors.FloodWaitError as e:
            print(f'пауза {e.seconds} c', flush=True)
            await asyncio.sleep(e.seconds + 5)
            continue
        for c in res.chats:
            n = getattr(c, 'participants_count', 0) or 0
            kind = 'чат' if getattr(c, 'megagroup', False) else 'канал'
            if (kind == 'чат' or wave in ('it', 'lars')) and c.username and n >= MIN_MEMBERS:
                seen.setdefault(c.username, (c.title, n, q if wave != 'it' else f'{kind}: {q}'))
        print(f'{i + 1}/{len(queries)} «{q}»: всего {len(seen)}', flush=True)
        await asyncio.sleep(random.uniform(6, 10))
    with open(out, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['username', 'title', 'members', 'query'])
        for u, (t, n, q) in sorted(seen.items(), key=lambda x: -x[1][1]):
            w.writerow([u, t, n, q])
    print(f'найдено {len(seen)} групп -> {out}')


def lead_filter():
    """Тот же фильтр 1, что в n8n, из filters/keywords.json."""
    K = json.load(open('/app/filters/keywords.json', encoding='utf-8'))
    one = lambda k: re.compile('|'.join(K[k]))
    strong, travel, ask, about = one('STRONG'), one('TRAVEL'), one('ASK'), one('ABOUT')
    ads = [re.compile(p) for p in K['ADS']]
    def check(text):
        t = text.lower().replace('ё', 'е')
        ad = sum(1 for r in ads if r.search(t)) >= 2
        lead = not ad and len(t) <= 1200 and bool(strong.search(t) or travel.search(t) or (ask.search(t) and about.search(t)))
        return lead, ad
    return check


MENTION = re.compile(r'(?:t\.me/|@)([a-zA-Z][a-zA-Z0-9_]{4,31})(?![a-zA-Z0-9_/])')


INVITE = re.compile(r't\.me/(?:\+|joinchat/)([A-Za-z0-9_-]{10,})')


async def scout(src):
    """Читает последние 400 сообщений каждой группы (без вступления) и считает, сколько там заявок в неделю."""
    check = lead_filter()
    names = [r['username'] for r in csv.DictReader(open(src, encoding='utf-8'))] if src.endswith('.csv') else \
        [c.split('/')[-1].lstrip('@') for c in chat_list(src)]
    out = os.environ.get('SCOUT_OUT', f'{DATA}/scout.csv')  # другой файл = перепроверить уже оценённые группы
    done = {r['username'] for r in csv.DictReader(open(out, encoding='utf-8'))} if os.path.exists(out) else set()
    new = not done
    f = open(out, 'a', newline='', encoding='utf-8')
    w = csv.writer(f)
    if new:
        w.writerow(['username', 'title', 'members', 'msgs_per_day', 'authors', 'leads_per_week', 'ads_pct', 'examples'])
    limit, checked = int(os.environ.get('SCOUT_LIMIT', 80)), 0  # бережём аккаунт: не больше 80 групп за запуск
    for i, u in enumerate(names):
        if u in done:
            continue
        if checked >= limit:
            print(f'лимит {limit} групп за запуск — остальное в следующий раз', flush=True)
            break
        checked += 1
        try:
            ent, note = await resolve_group(u)
            if isinstance(ent, str):  # не смогли прочитать: закрытый чат, канал без обсуждения, не группа
                w.writerow([u, *ent.split('\t'), '', '', '', '', note])
                continue
            full = await client(functions.channels.GetFullChannelRequest(ent))
            msgs = [m async for m in client.iter_messages(ent, limit=400) if m.message]
        except errors.FloodWaitError as e:
            if e.seconds > 600:  # дневной лимит на открытие групп: продолжим завтра с этого места
                print(f'Telegram просит паузу {e.seconds // 3600} ч — стоп, запусти scout снова завтра', flush=True)
                break
            await asyncio.sleep(e.seconds + 5)
            continue
        except Exception as e:
            print(f'{u}: {type(e).__name__}', flush=True)
            if not isinstance(e, (ConnectionError, OSError)):  # сбой сети не записываем: группу проверим в следующий раз
                w.writerow([u, '', '', '', '', '', '', f'error:{type(e).__name__}'])
            continue
        if len(msgs) < 20:
            w.writerow([u, ent.title, full.full_chat.participants_count, 0, 0, 0, 0, 'мёртвый']); continue
        days = max((msgs[0].date - msgs[-1].date).total_seconds() / 86400, 0.1)
        res = [(m, *check(m.message)) for m in msgs]
        mentions = {x.lower() for m in msgs for x in MENTION.findall(m.message)} - {u.lower()}
        with open(f'{DATA}/mentions.txt', 'a', encoding='utf-8') as mf:
            mf.writelines(f'{x}\t{u}\n' for x in mentions)
        invites = {x for m in msgs for x in INVITE.findall(m.message)}
        with open(f'{DATA}/invites.txt', 'a', encoding='utf-8') as inf:
            inf.writelines(f'https://t.me/+{x}\t{u}\n' for x in invites)
        leads = [m.message[:120].replace('\n', ' ') for m, lead, _ in res if lead]
        with open(f'{DATA}/scout_leads.jsonl', 'a', encoding='utf-8') as lf:  # все тексты для честной оценки (rate_chats.py)
            lf.write(json.dumps({'username': u, 'title': ent.title, 'members': full.full_chat.participants_count, 'days': days,
                                 'texts': [m.message[:600] for m, lead, _ in res if lead]}, ensure_ascii=False) + '\n')
        ads = sum(1 for _, _, ad in res if ad)
        w.writerow([u, ent.title, full.full_chat.participants_count, round(len(msgs) / days, 1),
                    len({m.sender_id for m in msgs}), round(len(leads) / days * 7, 1), round(100 * ads / len(msgs)),
                    (note + ' ' if note else '') + ' || '.join(leads[:3])])
        f.flush()
        print(f'{i + 1}/{len(names)} {u}: {len(leads)} лидов за {days:.0f} дн, реклама {100 * ads // len(msgs)}%', flush=True)
        await asyncio.sleep(random.uniform(3, 6))
    print(f'готово -> {out}')


async def main(cmd):
    global client
    # catch_up: после обрыва/перезапуска Telegram досылает пропущенные сообщения; connection_retries=-1 — не падать, а ждать связь
    client = TelegramClient(f'{DATA}/session{SUFFIX}', int(os.environ['TG_API_ID']), os.environ['TG_API_HASH'],
                            catch_up=cmd == 'listen', connection_retries=-1, retry_delay=10)
    if cmd == 'login':
        await client.start()
        me = await client.get_me()
        print('Вход выполнен:', me.first_name, me.username or '')
        return
    await client.connect()
    if not await client.is_user_authorized():
        sys.exit('Сначала: docker compose run --rm listener python tg.py login')
    if cmd == 'find':
        return await find()
    if cmd == 'scout':
        return await scout(sys.argv[2] if len(sys.argv) > 2 else f'{DATA}/found.csv')
    client.add_event_handler(on_message, events.NewMessage(incoming=True))
    asyncio.create_task(joiner())
    asyncio.create_task(watchdog())
    asyncio.create_task(watcher())
    print('Слушаю чаты…', flush=True)
    await client.run_until_disconnected()


if __name__ == '__main__':
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else 'listen'))
