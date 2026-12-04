import json, uuid, pathlib

OUT = pathlib.Path(__file__).parent / 'tg-parser.json'

K = json.loads((OUT.parent.parent / 'filters' / 'keywords.json').read_text())
FILTER1 = """// Фильтр 1 (бесплатный). Словарь — файл filters/keywords.json (его же использует скаут чатов).
// Проходит: STRONG, или TRAVEL, или (ASK и ABOUT); и меньше 2 признаков рекламы (ADS).
const K = """ + json.dumps({k: v for k, v in K.items() if k != '_'}, ensure_ascii=False) + """;
const re = list => new RegExp(list.join('|'), 'i');
const [reStrong, reTravel, reAsk, reAbout] = [re(K.STRONG), re(K.TRAVEL), re(K.ASK), re(K.ABOUT)];
const ads = K.ADS.map(p => new RegExp(p, 'i'));

return $input.all().filter(item => {
  const t = (item.json.body?.text || '').toLowerCase().replace(/ё/g, 'е');
  if (t.length > 1200 || ads.filter(r => r.test(t)).length >= 2) return false;
  const sure = reStrong.test(t) || reTravel.test(t);  // точные фразы: «кто летит», «передать документы в…»
  const board = /барахолк|объявлен|услуг|bazaar|маркет/i.test(item.json.body?.chat_title || '');
  item.json.body.sure = sure;  // если Gemini упадёт, без проверки пропустим только такие
  return sure || (!board && reAsk.test(t) && reAbout.test(t));  // в барахолках «вопрос + тема» — почти всегда объявление
}).map(item => ({ json: item.json.body }));
"""

PROMPT = (
    "Ты фильтр заявок для логистической компании (доставка посылок, документов и грузов между Россией и Грузией). "
    "Тебе дают сообщение из Telegram-чата. Ответь строго JSON по схеме.\n"
    "is_client=true, если автор САМ хочет что-то отправить/передать/перевезти и ищет, кто это сделает "
    "(в том числе спрашивает совет, кто как отправлял). is_client=false, если это реклама перевозчика или курьера, "
    "предложение «могу взять посылку», вакансия, новость, шутка или вопрос не про отправку вещей.\n"
    "Вопрос «кто летит/едет в X (из Y)?» без объяснения — почти всегда человек хочет передать посылку или документы "
    "с попутчиком: это is_client=true. Но «ищу попутчика (на машину) X–Y» без слов про посылку или вещи — это водитель или "
    "пассажир ищет, с кем ехать и скинуться на бензин: is_client=false.\n"
    "Если автор ищет место в машине или попутчика, чтобы ехать САМ (в том числе с животным, детьми или чемоданом), "
    "или ищет такси, трансфер, водителя для поездки — это пассажир: is_client=false. Клиент отправляет вещь без себя.\n"
    "Тоже is_client=false: ищут грузчиков, разнорабочих, помощь с переездом, курьера по городу («пешего курьера», "
    "«перевезти вещи, два пакета»), купить и привезти продукты по списку в пределах одного города, перевезти питомца к ветеринару. "
    "Тоже is_client=false: перевозка животных (ищут попутчика щенку, кошке), денежные переводы (Мультитрансфер, Золотая Корона), "
    "жалобы на почту или потерянную посылку, вопросы про трек-номер.\n"
    "Если перед текстом стоит пометка «(ответ на чужое сообщение)», автор обычно отвечает или советует другому: "
    "is_client=true только если он явно сам хочет что-то отправить.\n"
    "relevant=true только если один конец маршрута в Грузии, а другой в России, Беларуси или Казахстане (КЗ, РК) "
    "(в любую сторону), либо одна сторона — Грузия, а вторая не указана. Посылка между городами Грузии "
    "(Батуми → Кутаиси, Тбилиси → Батуми) тоже relevant=true. "
    "relevant=false для маршрутов внутри России, Беларуси или Казахстана (Минск → Брест, Москва → Питер), "
    "а также если второй конец в другой стране (Египет, ОАЭ, Армения, Европа, США, Турция, Бали), "
    "кроме случая, когда среди вариантов есть Россия (например, «из Дубая в Красноярск или Тбилиси» — relevant=true). "
    "Крым — relevant=false, туда не возим. "
    "Маршрут бери из текста. Название чата подсказывает, где автор, только если в тексте назван хоть один город или страна; "
    "если в тексте нет ни одного места — relevant=false.\n"
    "from/to: только города или страны, прямо названные в тексте или в названии чата. Ничего не додумывай: "
    "если место не названо — «не указано». cargo: что отправляют. weight: вес/объём или «не указано». "
    "deadline: сроки или «не указано». summary: одна короткая фраза на русском, суть заявки. "
    "urgent=true, если нужно срочно, сегодня-завтра, на этой неделе или человек ищет попутчика (значит торопится). "
    "big=true, если груз крупный или дорогой: техника (холодильник, телевизор, стиральная машина), мебель, переезд, "
    "много коробок, вес от 20 кг, товар для бизнеса или партия. Документы, лекарства, небольшая посылка — big=false. "
    "reply: первое сообщение автору в личку от менеджера службы доставки Ocean, 2–3 коротких предложения, на «вы», "
    "живым языком, как пишет человек, а не бот. Начни с «Здравствуйте!», затем скажи, что увидел его сообщение "
    "в чате (название чата дано в первой строке, напиши его без эмодзи) и перескажи его задачу своими словами. "
    "Затем одной фразой: мы возим посылки и документы между Россией и Грузией; если срочно — быстрее и надёжнее попутчика. "
    "Без ссылок, без телефонов, без цен, без конкретных дат и сроков доставки (их называет менеджер). "
    "Закончи вопросом, например: подсказать по срокам и стоимости?"
)

SCHEMA = {
    "type": "OBJECT",
    "properties": {k: {"type": t} for k, t in [
        ("is_client", "BOOLEAN"), ("relevant", "BOOLEAN"), ("from", "STRING"), ("to", "STRING"),
        ("cargo", "STRING"), ("weight", "STRING"), ("deadline", "STRING"), ("summary", "STRING"), ("urgent", "BOOLEAN"), ("big", "BOOLEAN"), ("reply", "STRING")]},
    "required": ["is_client", "relevant", "from", "to", "cargo", "weight", "deadline", "summary", "urgent", "big", "reply"],
}

GEN_CONFIG = {"temperature": 0, "responseMimeType": "application/json", "responseSchema": SCHEMA}
# Примеры, которые менеджер отметил кнопкой «Не заявка», дописываются в промпт (учимся на ошибках)
GEMINI_BODY = ("={{ JSON.stringify({ systemInstruction: { parts: [ { text: " + json.dumps(PROMPT, ensure_ascii=False) +
    " + ($('Примеры: собрать').first().json.junk.length ? '\\nСообщения, которые менеджер отметил как НЕ заявки — на похожие отвечай is_client=false:\\n- ' + $('Примеры: собрать').first().json.junk.join('\\n- ') : '') } ] }, "
    "generationConfig: " + json.dumps(GEN_CONFIG, ensure_ascii=False, indent=1) + ", "  # indent: «}}» в выражении n8n ломает его
    "contents: [ { role: 'user', parts: [ { text: 'Чат: ' + ($('Сообщение из Telegram').first().json.body.chat_title || '') + "
    "($('Сообщение из Telegram').first().json.body.is_reply ? '\\n(ответ на чужое сообщение)' : '') + '\\n\\n' + "
    "$('Фильтр 1: ключевые слова').first().json.text } ] } ] }) }}")

PARSE = r"""// Разбираем ответ Gemini и собираем карточку заявки.
// Если Gemini не ответил (лимит, сбой) — пропускаем только точные фразы фильтра 1 (sure) с Грузией, с пометкой «ИИ не проверил».
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const msg = $('Фильтр 1: ключевые слова').first().json;  // одно сообщение на запуск
let ai;
try {
  ai = JSON.parse($json.candidates[0].content.parts[0].text);
} catch (e) {
  ai = { is_client: true, relevant: !!msg.sure && /грузи[яюи]|тбилис|батум|кутаис|georgia|tbilisi|batumi/i.test(msg.text), unchecked: true, from: 'не указано', to: 'не указано',
         cargo: 'не указано', weight: 'не указано', deadline: 'не указано', summary: 'ИИ не проверил, смотри текст' };
}
// Ни откуда, ни куда не известно — это не наша заявка (спам «курьер 25$», грузчики), даже если ИИ решил иначе
const known = s => s && !/^не указан/i.test(s);
if (!ai.unchecked && !known(ai.from) && !known(ai.to)) ai.relevant = false;
// Грузия должна быть названа в тексте или в названии чата — иначе ИИ её выдумал (например, белорусский чат попутчиков)
const GE = /грузи[яюи]|тбилис|батум|кутаис|рустав|зугдиди|гори\b|боржом|кобулет|поти\b|телав|мцхет|гудаур|казбег|степанцминд|ларс|сарпи|georgia|tbilisi|batumi|kutaisi/i;
if (!ai.unchecked && !GE.test(msg.text + ' ' + (msg.chat_title || ''))) ai.relevant = false;
const v = s => (s && !/^не указан/i.test(s)) ? esc(s) : '—';
const r = s => known(s) ? esc(s) : '<i>❓ уточнить</i>';  // маршрут: не выдумываем, просим менеджера спросить
const isVk = msg.source === 'vk';
const author = isVk
  ? `<a href="https://vk.com/id${msg.sender_id}">${esc(msg.sender_name || 'автор')}</a> (ВК)`
  : `<a href="tg://user?id=${msg.sender_id}">${esc(msg.sender_name || 'автор')}</a>` + (msg.sender_username ? ` (@${esc(msg.sender_username)})` : '');
const chatUrl = isVk ? `https://vk.com/${msg.chat_username}` : (msg.chat_username ? `https://t.me/${msg.chat_username}` : '');
const chat = (chatUrl ? `<a href="${chatUrl}">${esc(msg.chat_title)}</a>` : esc(msg.chat_title)) + (isVk ? ' · ВКонтакте' : '');
const when = new Date(msg.date).toLocaleString('ru-RU', { timeZone: 'Asia/Tbilisi', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
const text = msg.text.length > 700 ? msg.text.slice(0, 700) + '…' : msg.text;
const card = [
  `${ai.big ? '💰 <b>КРУПНЫЙ ГРУЗ</b> ' : ''}${ai.urgent ? '🔥 <b>СРОЧНАЯ заявка</b>' : '📦 <b>Новая заявка на доставку</b>'}${ai.unchecked ? '  ⚠️ <i>ИИ не проверил</i>' : ''}`,
  '',
  `🛣 <b>Маршрут:</b> ${r(ai.from)} → ${r(ai.to)}`,
  `📋 <b>Что везти:</b> ${v(ai.cargo)}`,
  `⚖️ <b>Вес / объём:</b> ${v(ai.weight)}`,
  `⏰ <b>Сроки:</b> ${v(ai.deadline)}`,
  `💡 <b>Суть:</b> ${esc(ai.summary)}`,
  '',
  `<blockquote>${esc(text)}</blockquote>`,
  '',
  `👤 <b>Автор:</b> ${author}`,
  `💬 <b>${isVk ? 'Группа' : 'Чат'}:</b> ${chat}`,
  `🕒 ${when} (Тбилиси)`,
  ...(ai.reply ? ['', '✍️ <b>Ответ автору</b> (нажми, чтобы скопировать):', `<code>${esc(ai.reply)}</code>`] : []),
].join('\n');
// Один человек часто кидает одну заявку в 5 чатов: ключ = автор + начало текста
const norm = msg.text.toLowerCase().replace(/[^a-zа-я0-9]/g, '').slice(0, 80);
return [{ json: { ...msg, ...ai, unchecked: !!ai.unchecked, urgent: !!ai.urgent, card,
  dedup_key: `${isVk ? 'vk' : ''}${msg.sender_id}:${norm}`,
  author_link: isVk ? `https://vk.com/write${msg.sender_id}` : (msg.sender_username ? `https://t.me/${msg.sender_username}` : msg.msg_link) } }];
"""


def node(name, type_, ver, pos, params, **extra):
    return {"id": str(uuid.uuid4()), "name": name, "type": type_, "typeVersion": ver, "position": pos,
            "parameters": params, **extra}


STATUS_BUTTONS = [("✋ Взял", "taken"), ("🚫 Не заявка", "junk"), ("👤 Клиент", "client"), ("💰 Сделка", "deal")]
DUP = r"""// Тот же текст уже был — молча пропускаем. Карточка этого автора за последние сутки — не шлём новую,
// а пишем ответом на старую («написал ещё в чат…»). Писал раньше, чем сутки назад — новая карточка с пометкой «повторно».
const ai = $('Разбор ответа ИИ').first().json;
const prev = $input.all().map(i => i.json).filter(r => r.id);
if (prev.some(r => r.dedup_key === ai.dedup_key)) return [];
const day = Date.now() - 864e5;
const recent = prev.find(r => new Date(r.createdAt).getTime() > day && r.card_msg_id);
const older = prev.filter(r => new Date(r.createdAt).getTime() <= day);
return [{ json: { dup: !!recent, row: recent || null,
  repeat_since: !recent && older.length ? older[older.length - 1].createdAt : '' } }];
"""
TABLE = {"__rl": True, "mode": "name", "value": "tg_leads"}
# status: taken / junk / client / deal (кнопки карточки, ставит bot.py); card_msg_id и reminded — для напоминаний
COLS = ["urgent", "dedup_key", "chat_title", "msg_link", "sender_id", "sender_username", "sender_name", "text",
        "route_from", "route_to", "cargo", "weight", "deadline", "summary", "unchecked"]
SRC = {"route_from": "from", "route_to": "to"}

nodes = [
    node("Сообщение из Telegram", "n8n-nodes-base.webhook", 2.1, [0, 300],
         {"httpMethod": "POST", "path": "tg-parser", "authentication": "headerAuth", "options": {}},
         webhookId="tg-parser",
         credentials={"httpHeaderAuth": {"id": "__WEBHOOK_CRED__", "name": "TG Parser: секрет webhook"}}),
    node("Фильтр 1: ключевые слова", "n8n-nodes-base.code", 2, [240, 300], {"jsCode": FILTER1}),
    node("Фильтр 2: Gemini", "n8n-nodes-base.httpRequest", 4.2, [480, 300], {
        "method": "POST",
        "url": "=https://generativelanguage.googleapis.com/v1beta/models/{{ $('Настройки').first().json.gemini_model }}:generateContent",
        "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
        "sendBody": True, "specifyBody": "json", "jsonBody": GEMINI_BODY, "options": {"timeout": 30000}},
        credentials={"httpHeaderAuth": {"id": "__GEMINI_CRED__", "name": "TG Parser: ключ Gemini"}},
        retryOnFail=True, maxTries=3, waitBetweenTries=5000, onError="continueRegularOutput"),
    # Бесплатный Gemini часто отвечает «слишком много запросов». Тогда ждём минуту и спрашиваем ещё раз,
    # а не шлём карточку без проверки (такие и были мусором 03.12).
    node("ИИ ответил?", "n8n-nodes-base.if", 2.2, [0, 0], {
        "conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                       "combinator": "and", "conditions": [
            {"id": str(uuid.uuid4()), "leftValue": "={{ !!$json.candidates }}", "rightValue": "",
             "operator": {"type": "boolean", "operation": "true", "singleValue": True}}]},
        "looseTypeValidation": True, "options": {}}),
    node("Подождать минуту", "n8n-nodes-base.wait", 1.1, [0, 0], {"resume": "timeInterval", "amount": 60, "unit": "seconds"}, webhookId=str(uuid.uuid4())),
    node("Разбор ответа ИИ", "n8n-nodes-base.code", 2, [720, 300], {"jsCode": PARSE}),
    node("Клиент и наш маршрут?", "n8n-nodes-base.if", 2.2, [960, 300], {
        "conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                       "combinator": "and", "conditions": [
            {"id": str(uuid.uuid4()), "leftValue": "={{ $json.is_client }}", "rightValue": "",
             "operator": {"type": "boolean", "operation": "true", "singleValue": True}},
            {"id": str(uuid.uuid4()), "leftValue": "={{ $json.relevant }}", "rightValue": "",
             "operator": {"type": "boolean", "operation": "true", "singleValue": True}}]},
        "looseTypeValidation": True, "options": {}}),
    # Склейка: один человек пишет в 2–3 чата разными словами. Последние заявки этого автора:
    node("Автор уже писал?", "n8n-nodes-base.dataTable", 1.1, [0, 0], {
        "resource": "row", "operation": "get", "dataTableId": TABLE, "limit": 10, "orderBy": True,
        "orderByColumn": "createdAt", "orderByDirection": "DESC",
        "filters": {"conditions": [{"keyName": "sender_id", "condition": "eq", "keyValue": "={{ String($json.sender_id) }}"}]}},
        alwaysOutputData=True, executeOnce=True),
    node("Склейка", "n8n-nodes-base.code", 2, [0, 0], {"jsCode": DUP}),
    node("Уже есть карточка за сутки?", "n8n-nodes-base.if", 2.2, [0, 0], {
        "conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                       "combinator": "and", "conditions": [
            {"id": str(uuid.uuid4()), "leftValue": "={{ $json.dup }}", "rightValue": "",
             "operator": {"type": "boolean", "operation": "true", "singleValue": True}}]},
        "looseTypeValidation": True, "options": {}}),
    node("Повтор: ответ на карточку", "n8n-nodes-base.telegram", 1.2, [0, 0], {
        "resource": "message", "operation": "sendMessage",
        "chatId": "={{ $('Настройки').first().json.manager_chat_id }}",
        "text": "={{ '🔁 <b>Тот же автор написал ещё в чат</b> «' + $('Разбор ответа ИИ').first().json.chat_title.replace(/[<>&]/g, '') + '»:\\n<blockquote>' + $('Разбор ответа ИИ').first().json.text.slice(0, 500).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;') + '</blockquote>' }}",
        "additionalFields": {"appendAttribution": False, "parse_mode": "HTML", "disable_web_page_preview": True,
                             "reply_to_message_id": "={{ Number($json.row.card_msg_id) }}"}},
        credentials={"telegramApi": {"id": "__TG_CRED__", "name": "TG Parser: бот заявок"}}),
    node("Повтор: записать чат", "n8n-nodes-base.dataTable", 1.1, [0, 0], {
        "resource": "row", "operation": "update", "dataTableId": TABLE,
        "filters": {"conditions": [{"keyName": "id", "condition": "eq", "keyValue": "={{ $('Склейка').first().json.row.id }}"}]},
        "columns": {"mappingMode": "defineBelow", "matchingColumns": [], "schema": [
            {"id": "also_chats", "displayName": "also_chats", "required": False, "defaultMatch": False, "display": True,
             "type": "string", "readOnly": False, "removed": False}],
            "value": {"also_chats": "={{ [$('Склейка').first().json.row.also_chats, $('Разбор ответа ИИ').first().json.chat_title].filter(Boolean).join(' | ') }}"}},
        "options": {}}),
    node("Записать в таблицу", "n8n-nodes-base.dataTable", 1.1, [1680, 280], {
        "resource": "row", "operation": "insert", "dataTableId": TABLE,
        "columns": {"mappingMode": "defineBelow", "matchingColumns": [], "schema": [
            {"id": c, "displayName": c, "required": False, "defaultMatch": False, "display": True,
             "type": "boolean" if c in ("unchecked", "urgent") else "string", "readOnly": False, "removed": False} for c in COLS],
            "value": {c: f"={{{{ $('Разбор ответа ИИ').first().json.{SRC.get(c, c)} }}}}" for c in COLS}},
        "options": {}}),
    node("Карточка в Telegram", "n8n-nodes-base.telegram", 1.2, [1440, 280], {
        "resource": "message", "operation": "sendMessage",
        "chatId": "={{ $('Настройки').first().json.manager_chat_id }}", "text": "={{ ($('Склейка').first().json.repeat_since ? '🔁 <b>Пишет повторно</b> (первый раз ' + new Date($('Склейка').first().json.repeat_since).toLocaleDateString('ru-RU', { timeZone: 'Asia/Tbilisi', day: '2-digit', month: '2-digit' }) + ') — горячий клиент\\n' : '') + $('Разбор ответа ИИ').first().json.card }}",
        "replyMarkup": "inlineKeyboard",
        "inlineKeyboard": {"rows": [{"row": {"buttons": [
            {"text": "📩 Открыть сообщение", "additionalFields": {"url": "={{ $('Разбор ответа ИИ').first().json.msg_link }}"}},
            {"text": "✍️ Написать автору", "additionalFields": {"url": "={{ $('Разбор ответа ИИ').first().json.author_link }}"}}]}},
            {"row": {"buttons": [{"text": t, "additionalFields": {"callback_data": f"={{{{ 'st:{k}:' + $json.id }}}}"}}
                                 for t, k in STATUS_BUTTONS]}}]},
        "additionalFields": {"appendAttribution": False, "parse_mode": "HTML", "disable_web_page_preview": True}},
        credentials={"telegramApi": {"id": "__TG_CRED__", "name": "TG Parser: бот заявок"}}),
]
nodes += [
    node("Запомнить карточку", "n8n-nodes-base.dataTable", 1.1, [0, 0], {
        "resource": "row", "operation": "update", "dataTableId": TABLE,
        "filters": {"conditions": [{"keyName": "id", "condition": "eq", "keyValue": "={{ $('Записать в таблицу').first().json.id }}"}]},
        "columns": {"mappingMode": "defineBelow", "matchingColumns": [], "schema": [
            {"id": "card_msg_id", "displayName": "card_msg_id", "required": False, "defaultMatch": False, "display": True,
             "type": "string", "readOnly": False, "removed": False}],
            "value": {"card_msg_id": "={{ String($json.result.message_id) }}"}},
        "options": {}}),
    # Примеры «не заявка» от менеджера: последние 15 штук
    node("Примеры: не заявка", "n8n-nodes-base.dataTable", 1.1, [0, 0], {
        "resource": "row", "operation": "get", "dataTableId": TABLE, "limit": 15, "orderBy": True,
        "orderByColumn": "updatedAt", "orderByDirection": "DESC",
        "filters": {"conditions": [{"keyName": "status", "condition": "eq", "keyValue": "junk"}]}},
        alwaysOutputData=True, executeOnce=True),
    node("Примеры: собрать", "n8n-nodes-base.code", 2, [0, 0], {"jsCode":
        "return [{ json: { junk: $input.all().map(i => (i.json.text || '').slice(0, 300).replace(/\\s+/g, ' ')).filter(Boolean) } }];"}),
]
# Настройки — сразу после webhook, чтобы всё менялось в одном месте
settings = node("Настройки", "n8n-nodes-base.set", 3.4, [120, 520], {
    "mode": "raw", "jsonOutput": '={\n  "gemini_model": "__MODEL__",\n  "manager_chat_id": "__CHAT_ID__"\n}', "options": {}})
nodes.insert(1, settings)
nodes[2]["position"] = [360, 300]  # фильтр 1
# Фильтр 1 берёт body из webhook, поэтому настройки ставим ПОСЛЕ фильтра — дешевле
order = ["Сообщение из Telegram", "Фильтр 1: ключевые слова", "Настройки", "Примеры: не заявка", "Примеры: собрать",
         "Фильтр 2: Gemini", "Разбор ответа ИИ", "Клиент и наш маршрут?", "Автор уже писал?", "Склейка", "Уже есть карточка за сутки?", "Записать в таблицу",
         "Карточка в Telegram", "Запомнить карточку"]
for i, n in enumerate(order):
    next(x for x in nodes if x["name"] == n)["position"] = [i * 240, 300]
# Настройки пропускают данные дальше: raw-режим заменяет json, поэтому включаем includeOtherFields
settings["parameters"]["includeOtherFields"] = True
settings["parameters"]["include"] = "all"

sticky = lambda name, pos, w, h, color, text: node(name, "n8n-nodes-base.stickyNote", 1, pos,
                                                  {"content": text, "width": w, "height": h, "color": color})
nodes += [
    sticky("Заметка: как работает", [-40, -60], 1000, 300, 4,
           "## Парсер заявок из Telegram-чатов\n"
           "1. **Слушатель** (`listener/tg.py`, второй аккаунт) шлёт сюда каждое новое сообщение из групп.\n"
           "2. **Фильтр 1** — бесплатно по словам: «просьба» + «доставка», без рекламы. Проходит ~1–5%.\n"
           "3. **Фильтр 2** — Gemini (бесплатно): клиент или перевозчик, маршрут Россия ↔ Грузия, вес, сроки.\n"
           "4. **Дедупликация** по таблице `tg_leads` → карточка в бот → запись в таблицу.\n\n"
           "Webhook закрыт заголовком `X-Webhook-Secret` (n8n открыт наружу через ngrok)."),
    sticky("Заметка: настройки", [440, 480], 520, 220, 6,
           "### Что можно менять\n- **Настройки**: модель Gemini и куда слать (chat id лички или группы менеджеров).\n"
           "- **Фильтр 1**: списки слов ASK / ABOUT / ADS.\n- **Фильтр 2**: текст промпта в теле запроса.\n"
           "Если Gemini упал или кончился лимит — карточка всё равно придёт с пометкой ⚠️."),
    sticky("Заметка: таблица", [1400, 480], 520, 200, 5,
           "### Data Table `tg_leads`\nВсе отправленные заявки. Повтор того же текста от того же автора "
           "(кинул в 5 чатов) второй раз не придёт.\nКнопка «Написать автору» ведёт на @username, "
           "а если его нет — на само сообщение."),
]

c = lambda a, b: {a: {"main": [[{"node": b, "type": "main", "index": 0}]]}}
connections = {}
# Gemini → «ИИ ответил?»: да → разбор; нет → минута ожидания → Gemini (повтор) → разбор
gem = next(x for x in nodes if x["name"] == "Фильтр 2: Gemini")
retry = json.loads(json.dumps(gem)); retry.update(id=str(uuid.uuid4()), name="Фильтр 2: Gemini (повтор)")
nodes.append(retry)
for a, b in zip(order, order[1:]):
    connections.update(c(a, b))
connections["Фильтр 2: Gemini"] = {"main": [[{"node": "ИИ ответил?", "type": "main", "index": 0}]]}
connections["ИИ ответил?"] = {"main": [[{"node": "Разбор ответа ИИ", "type": "main", "index": 0}],
                                       [{"node": "Подождать минуту", "type": "main", "index": 0}]]}
connections.update(c("Подождать минуту", "Фильтр 2: Gemini (повтор)"))
connections.update(c("Фильтр 2: Gemini (повтор)", "Разбор ответа ИИ"))
for i, n in enumerate(["ИИ ответил?", "Подождать минуту", "Фильтр 2: Gemini (повтор)"]):
    next(x for x in nodes if x["name"] == n)["position"] = [(order.index("Фильтр 2: Gemini") + i) * 240, 520]
# «Уже есть карточка за сутки?»: да (выход 0) — ответ на старую карточку, нет (выход 1) — новая карточка
connections["Уже есть карточка за сутки?"] = {"main": [[{"node": "Повтор: ответ на карточку", "type": "main", "index": 0}],
                                                       [{"node": "Записать в таблицу", "type": "main", "index": 0}]]}
connections.update(c("Повтор: ответ на карточку", "Повтор: записать чат"))
for i, n in enumerate(["Повтор: ответ на карточку", "Повтор: записать чат"]):
    next(x for x in nodes if x["name"] == n)["position"] = [(order.index("Записать в таблицу") + i) * 240, 520]

wf = {"name": "TG Parser: заявки из чатов", "nodes": nodes, "connections": connections,
      "settings": {"executionOrder": "v1", "saveDataSuccessExecution": "all", "timezone": "Asia/Tbilisi"}}
# n8n считает «}}» концом выражения: внутри выражений их быть не должно (иначе Gemini молча получает «invalid syntax»)
for n in nodes:
    for v in n["parameters"].values():
        if isinstance(v, str) and v.startswith("={{"):
            assert "}}" not in v[3:-2], f'«}}}}» внутри выражения в узле {n["name"]}'
OUT.write_text(json.dumps(wf, ensure_ascii=False, indent=2))
print('written', OUT)
