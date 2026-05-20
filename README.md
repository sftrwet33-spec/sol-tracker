# 🔭 SOL Wallet Tracker — Инструкция запуска

## Что это
Telegram-бот + webhook-сервер для отслеживания Solana-кошельков.
При каждой транзакции прилетает алерт в Telegram с деталями.

---

## Шаг 1 — Создай Telegram бота

1. Открой [@BotFather](https://t.me/BotFather) в Telegram
2. Отправь `/newbot`
3. Придумай имя и username (напр. `MySolTrackerBot`)
4. Скопируй **BOT_TOKEN**

Узнай свой CHAT_ID:
- Открой [@userinfobot](https://t.me/userinfobot)
- Отправь `/start` — он покажет твой ID

---

## Шаг 2 — Получи Helius API ключ

1. Зайди на [helius.dev](https://helius.dev)
2. Зарегистрируйся (бесплатно)
3. В Dashboard → API Keys → скопируй ключ

---

## Шаг 3 — Сервер для вебхуков (бесплатно)

Нужен публичный URL для приёма POST от Helius.

### Вариант A: Railway (рекомендую)
```bash
# Установи Railway CLI
npm install -g @railway/cli

# Залогинься и деплой
railway login
railway init
railway up
```
Получишь URL типа `https://sol-tracker-xxx.railway.app`

### Вариант B: ngrok (для тестов локально)
```bash
# Установи ngrok: https://ngrok.com
ngrok http 8080
# Получишь временный URL типа https://xxxx.ngrok.io
```

---

## Шаг 4 — Настрой .env

```bash
cp .env.example .env
nano .env   # или открой в любом редакторе
```

Заполни все поля:
```
BOT_TOKEN=твой_токен_от_BotFather
CHAT_ID=твой_telegram_id
HELIUS_API_KEY=твой_helius_ключ
WEBHOOK_URL=https://твой-адрес.railway.app
WEBHOOK_SECRET=любой_секрет_123
PORT=8080
```

---

## Шаг 5 — Установи зависимости и запусти

```bash
# Установи Python 3.10+
# https://python.org

# Создай виртуальное окружение (опционально)
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

# Установи зависимости
pip install -r requirements.txt

# Запусти!
bash run.sh
```

---

## Как пользоваться

1. Открой бота в Telegram, нажми `/start`
2. Нажми **➕ Добавить** и отправь Solana-адрес
3. Дай кошельку название
4. Всё! При каждой транзакции придёт алерт 🔔

### Кнопки бота:
| Кнопка | Что делает |
|--------|-----------|
| 👛 Мои кошельки | Список с управлением |
| ➕ Добавить | Добавить новый кошелёк |
| 📊 Статистика | Сколько tx поймано |
| 🔔/🔕 Алерты | Вкл/выкл все уведомления |
| ⚙️ Настройки | Доп. опции |

### Быстрые команды:
```
/add <адрес>   — добавить кошелёк
/list          — список кошельков
/stats         — статистика
```

---

## Структура проекта

```
sol_tracker/
├── bot/
│   └── bot.py              # Telegram бот
├── webhook/
│   └── webhook_server.py   # HTTP сервер для Helius
├── wallets.json            # База кошельков (создаётся автоматически)
├── requirements.txt
├── .env                    # Твои ключи (не коммить!)
└── run.sh                  # Запуск всего
```

---

## Часто задаваемые вопросы

**Q: Алерт не приходит?**
A: Проверь что WEBHOOK_URL доступен публично и Helius зарегистрировал вебхук.
   Жми ⚙️ → "Обновить вебхуки Helius" в боте.

**Q: Бесплатный лимит Helius?**
A: 1 млн кредитов/мес. Для трекинга 10-20 кошельков хватит с запасом.

**Q: Можно трекать несколько человек?**
A: Сейчас один CHAT_ID. Для мульти-юзер нужно добавить таблицу пользователей в DB.
